"""Books and lesson notes on an isolated database. No external services."""
import pytest
from PySide6.QtCore import Qt, QEvent
from PySide6.QtGui import QFont
from PySide6.QtPdf import QPdfDocument
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.lesson_notes import NoteStore, local_note, summarize
from english_typing_trainer.services.study_notebook import Topic
from english_typing_trainer.services.study_words import study_words
from english_typing_trainer.services.translation_provider import DeepSeekTranslationProvider, TranslationResult
from english_typing_trainer.services.word_books import WordBooks
from english_typing_trainer.ui.main_window import MainWindow
from english_typing_trainer.ui.notebook_pdf import export_book
from english_typing_trainer.ui.paragraph_review import ParagraphReview
from english_typing_trainer.ui.word_review import WordReview

LESSON = ("ai-large-models", "ai-l1-u01-d01")


def settle():
    for _ in range(4):
        QApplication.processEvents()


@pytest.fixture()
def context(tmp_path):
    app = QApplication.instance() or QApplication([])
    ctx = build_app_context(data_dir=tmp_path / "data", credential_store=MemoryCredentialStore("test"))
    yield ctx
    ctx.database.close()
    app.processEvents()


@pytest.fixture()
def window(context, monkeypatch):
    w = MainWindow(context)
    w.settings.vocabulary_auto_enrich = False
    w.sentence_practice_view.content_preparation_requested.disconnect()
    monkeypatch.setattr(w, "_request_speech_internal", lambda *a, **kw: None)
    w.resize(1280, 720)
    w.show()
    settle()
    yield w
    w.current_practice_saved = True
    w.close()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QTest.qWait(10)


def test_books_share_history_across_forms_and_resume_forgotten(context):
    vocab = context.vocabulary_learning_service
    a = vocab.collect_dictionary_word("responding", "回应")
    vocab.collect("respond")
    vocab.collect("responded", sentence="They responded.")
    books = WordBooks(context)
    assert books.rows("daily")[0]["root"] == "respond"
    assert books.rows("other")[0]["forms"].count("responded") == 1
    assert len(books.rows()) == 1
    service = context.fsrs_review_service
    cards = service.build_today_queue().items
    assert len(cards) == 2
    service.rate(cards[0].card.id, "good")
    service.defer(cards[1].card.id)
    books.set_mastered([a.entry.id], True)
    assert service.preview_today_count() == 0
    assert not WordBooks(context).rows("daily", status="active")
    assert not study_words("responds", context.database, paragraph=True)[0].highlight
    books.set_mastered([a.entry.id], False)
    assert len(service.build_today_queue().items) == 2
    assert service.repository.get_card(cards[0].card.id).last_reviewed_at_utc
    assert study_words("responds", context.database, paragraph=True)[0].highlight


def test_old_forms_remain_intact_and_share_mastery_across_two_courses(context, tmp_path):
    vocab = context.vocabulary_learning_service
    first, other = context.course_repository.list_courses()[:2]
    for course, term in ((first, "responding"), (other, "respond")):
        lesson = course.levels[0].units[0].lessons[0]
        item = context.course_capability_service.lesson_items(course.course_id, lesson.lesson_id)[0]
        if term == "responding":
            # Simulate a pre-upgrade spelling being the entry key.
            row = vocab.collect(term, content_ref=item.ref)
            with context.database.transaction() as db:
                db.execute("UPDATE vocabulary_entries SET normalized_word='responding' WHERE id=?", (row.entry.id,))
        else:
            vocab.collect(term, content_ref=item.ref)
    text = tmp_path / "article.txt"
    text.write_text("It will respond.", encoding="utf-8")
    article = context.article_library.import_txt_file(text, 500).article
    vocab.collect("respond", article_id=article.id, sentence="It will respond.")
    book = WordBooks(context)
    assert len(book.rows()) == 1
    assert set(book.entries["respond"]["books"]) == {
        "course:" + first.stable_key, "course:" + other.stable_key, f"article:{article.id}"}
    book.set_mastered([row.entry.id], True)
    assert len(WordBooks(context).rows(status="mastered")) == 1
    assert vocab.repository.get_by_word("responding").id == row.entry.id
    assert len(vocab.detail(row.entry.id)[1]) == 3


def test_drills_and_due_round_keep_course_context(window, context):
    vocab = context.vocabulary_learning_service
    vocab.collect("coffee")
    vocab.collect_dictionary_word("chat", "聊天")
    item = context.course_capability_service.lesson_items(*LESSON)[0]
    word = item.text.split()[-1].rstrip(".")
    saved = vocab.collect(word, content_ref=item.ref)
    with context.database.transaction() as db:
        db.execute("UPDATE vocabulary_entries SET created_at=date('now','localtime','-1 day')")
    page = window.vocabulary_page
    window._show_vocabulary()
    page.shelf.select("course:" + item.ref.course_stable_key)
    settle()
    assert page.lesson_combo.count() == 2
    assert len(page._rows) == 1
    page.review_book.click()
    settle()
    drill = window.word_learning_page
    assert len(drill.queue) == 1 and drill.current_context.id == saved.context.id
    drill.mastery_button.click()
    assert drill.state.status == "mastered"
    drill.mastery_button.click()
    assert drill.state.status == "learning"
    drill.back_button.click()
    settle()
    page.review_scope.setCurrentIndex(1)
    page.today_review_button.click()
    settle()
    assert len(window.fsrs_review_page.items) == 1
    assert all(i.context.id == saved.context.id for i in window.fsrs_review_page.items)
    assert not context.fsrs_review_service.build_today_queue(scope={}).items


def test_drawer_archive_undo_and_add_again_leave_input_untouched(window, context):
    w = window
    w._start_course_lesson(*LESSON, "manual")
    settle()
    v = w.sentence_practice_view
    QTest.keyClicks(v.input_edit, v.current_sentence.text)
    settle()
    word = v.review.words[-1]
    v.review.buttons[len(v.review.words)-1][1].click()
    saved = context.vocabulary_learning_service.collect_dictionary_word(word.text, "测试")
    settle()
    assert len(WordBooks(context).by_id[saved.entry.id]["books"]) == 2
    original = v.input_edit.toPlainText()
    w._open_dictionary_card()
    settle()
    d = w.dictionary_card
    d.triangle.click()
    settle()
    assert d.drawer.books.currentData() == v.notebook.topic.book
    assert d.drawer.list.count() == 1
    def master():
        group = d.drawer.list.itemWidget(d.drawer.list.item(0))
        group.findChild(QPushButton).click()
        settle()
        assert not WordBooks(context).rows(status="active")
    master()
    d.drawer.undo_bar.undo.click()
    settle()
    assert len(WordBooks(context).rows(status="active")) == 1
    master()
    QTest.keyClick(d.input, Qt.Key_Escape)
    settle()
    assert v.input_edit.toPlainText() == original
    assert v.input_edit.hasFocus() and v.review.words[-1].mastered
    v.review.buttons[len(v.review.words)-1][1].click()
    settle()
    assert not WordBooks(context).rows(status="mastered")
    assert len(WordBooks(context).by_id[saved.entry.id]["sources"]) == 2


def test_phrase_positions_local_senses_and_saved_only(context):
    v = WordReview()
    text = "The app is not responding."
    v.display(text, context.database, translation="应用没有响应。")
    group = v.groups[-1][2]
    assert group.meaning == "没有响应"
    assert text[group.start:group.end] == "not responding"
    assert len(v.buttons) == 5
    v.collect.connect(lambda term, a, b: context.vocabulary_learning_service.collect(term))
    v._save(group)
    v.display(text, context.database, paragraph=True)
    assert not v.buttons and [g.text for _, _, g in v.groups if g.highlight] == ["not responding"]
    assert study_words("Save money.", translation="节省开支。")[0].meaning == "节省"
    assert study_words("Save it.", translation="保存文件。")[0].meaning == "保存"
    v.close()


def test_starred_words_stack_with_existing_phrases_without_moving_controls(context):
    review = WordReview()
    review.resize(680, 100)
    review.display("The beacon is not responding.", context.database, translation="信标没有响应。")
    review.show()
    phrase = review.groups[-1][2]
    assert phrase.meaning == "没有响应" and not review.word_gloss_boxes
    selected = []
    heard = []

    def collect(word, start, end):
        selected.append((word, start, end))
        context.vocabulary_learning_service.collect(word, sentence=review.source, start_offset=start, end_offset=end)
        review.mark_saved(word)

    review.collect.connect(collect)
    review.pronounce.connect(heard.append)
    try:
        star = review.buttons[4][1]
        old_height = review.height()
        QTest.mouseClick(star, Qt.LeftButton)
        settle()
        assert star.text() == "★" and review.height() > old_height
        gloss, area = review.word_gloss_boxes[4]
        group, phrase_area, form = review.group_boxes[-1]
        assert gloss == "响应" and form == "原形 respond"
        assert group is phrase and group.meaning == "没有响应"
        assert area.center().x() == review.boxes[4].center().x()
        assert review.boxes[4].bottom() < area.top() < area.bottom() < phrase_area.top()
        assert review._hit(area.center()) is None
        assert review._hit(phrase_area.center()) is phrase
        assert not phrase.saved
        review.buttons[4][0].click()
        review._sound(phrase.text)
        assert heard == ["responding", "not responding"]
        review._save(phrase)
        assert [review.source[a:b] for _, a, b in selected] == ["responding", "not responding"]
        review.refresh_saved()
        assert review.word_gloss_boxes[4][0] == "响应"
        assert review.groups[-1][2].meaning == "没有响应" and review.groups[-1][2].saved
        review.display(review.source, context.database, paragraph=True)
        assert not review.word_gloss_boxes and not review.buttons
        assert review.groups[-1][2].meaning == "没有响应"
    finally:
        review.close()


def test_more_than_three_starred_words_fit_and_preserve_supplied_phrases(context):
    review = WordReview()
    text = "Explain another likely cause in simple English."
    hints = [{"expression": "likely cause", "meaning": "可能的起因"},
             {"expression": "cause", "meaning": "原因"}]
    for i in (0, 2, 3, 4, 5, 6):
        word = text.split()[i].strip(".")
        context.vocabulary_learning_service.collect(word, sentence=text, start_offset=text.index(word))
    review.display(text, context.database, expressions=hints, translation="用简单的英语解释另一种可能的原因。")
    try:
        for width in (1020, 310, 128):
            review._place(width)
            assert [g for g, _ in review.word_gloss_boxes.values()] == ["解释", "可能的", "原因", "用", "简单的", "英语"]
            assert review.meaning_for("likely cause") == "可能的起因"
            assert review.meaning_for("cause") == "原因"
            assert review._hit(review.group_boxes[2][1].center()).text == "likely cause"
            areas = [*review.boxes, *(r for _, r in review.word_gloss_boxes.values()),
                     *(r for _, r, _ in review.group_boxes if r.height())]
            for i, rect in enumerate(areas):
                assert rect.left() >= 0 and rect.right() < width and rect.bottom() < review.height()
                assert not any(rect.intersects(other) for other in areas[i+1:])
    finally:
        review.close()


def test_saved_word_sense_is_scoped_to_current_sentence(context):
    vocab = context.vocabulary_learning_service
    vocab.collect_dictionary_word("bank", "银行", "She visited a bank.")
    review = WordReview()
    try:
        review.display("We sat on the bank.", context.database, translation="我们坐在河岸上。")
        assert review.word_gloss_boxes[4][0] == "河岸"
        review.display("She visited a bank.", context.database)
        assert review.word_gloss_boxes[3][0] == "银行"
    finally:
        review.close()


def test_course_explanation_is_automatic_once_and_independent_of_notes(window, monkeypatch):
    calls = []

    def translate(provider, text, **kw):
        calls.append((text, kw["previous"], kw["following"]))
        return TranslationResult("先看这个词。\n再看整句。", [])

    monkeypatch.setattr(DeepSeekTranslationProvider, "translate", translate)
    window._start_course_lesson(*LESSON, "manual")
    v = window.sentence_practice_view
    settle()
    first = v.current_sentence
    assert v.auto_explain.isChecked() and not calls
    QTest.keyClicks(v.input_edit, first.text)
    assert window._thread_pool.waitForDone(2000)
    settle()
    assert calls == [(first.normalized_text, "", "")]
    assert v.input_edit.hasFocus() and v.translation_status.isHidden()
    assert v.translation_body.isVisible() and v.note_text.isVisible()
    gap = v.explanation_card.y() - v.translation_body.geometry().bottom() - 1
    assert gap == v.translation_text.fontMetrics().lineSpacing()
    assert v.note_text._font.styleStrategy() & QFont.NoSubpixelAntialias
    assert v.note_text.text() == "先看这个词。\n再看整句。"
    assert v.notes.entries.isVisible() and not v.notes.current.ai
    v.notes.collapse.click()
    assert not v.notes.entries.isVisible() and v.note_text.isVisible()
    QTest.keyClick(v.input_edit, Qt.Key_F2)
    assert not v.note_text.isVisible()
    QTest.keyClick(v.input_edit, Qt.Key_F2)
    assert v.note_text.isVisible() and not v.notes.entries.isVisible()
    assert len(calls) == 1
    QTest.mouseClick(v.auto_explain, Qt.LeftButton)
    assert not v.notes.store.option("auto_explain")
    QTest.keyClick(v.input_edit, Qt.Key_Return)
    settle()
    QTest.keyClicks(v.input_edit, v.current_sentence.text)
    assert window._thread_pool.waitForDone(2000)
    settle()
    assert len(calls) == 1 and v.note_text.isHidden()
    v.auto_explain.click()
    assert window._thread_pool.waitForDone(2000)
    settle()
    assert len(calls) == 2 and v.note_text.isVisible()
    assert v.notes.store.option("auto_explain")


def test_course_explanation_skips_paragraph_and_keeps_legacy_cache(window, monkeypatch):
    calls = []
    monkeypatch.setattr(DeepSeekTranslationProvider, "translate", lambda *a, **kw: calls.append(a))
    window._start_course_lesson(*LESSON, "manual")
    v = window.sentence_practice_view
    settle()
    from hashlib import sha256
    from english_typing_trainer.ui.sentence_notes import NOTE_PROMPT

    raw = "\0".join((NOTE_PROMPT, v.note_model, v.current_sentence.normalized_text))
    path = window.sentence_notes.directory / (sha256(raw.encode()).hexdigest() + ".txt")
    path.parent.mkdir(exist_ok=True)
    path.write_text("原来的讲解。第二点。", encoding="utf8")
    QTest.keyClicks(v.input_edit, v.current_sentence.text)
    settle()
    assert v.note_text.isVisible() and v.note_text.text() == "原来的讲解。第二点。"
    QTest.keyClick(v.input_edit, Qt.Key_Return)
    v.review_indices.add(v.learning.current_index)
    QTest.keyClicks(v.input_edit, v.current_sentence.text)
    assert window._thread_pool.waitForDone(2000)
    settle()
    assert v.notes.summary and not v.explanation_card.isVisible() and not calls


def test_explanation_lines_and_local_usage():
    from english_typing_trainer.ui.review_widgets import explanation_points

    assert explanation_points("这句里的“保存。”是引用。再看 when；最后看动词。") == [
        "这句里的“保存。”是引用。", "再看 when；", "最后看动词。"]
    assert explanation_points("1. 第一行。\n• 第二行。") == ["第一行。", "第二行。"]
    note = local_note("a", 1, "The app closes when I click Save.", core=("closes", "Save"))
    assert [r[1] for r in note.rows] == ["close → closes", "click Save"]


def test_ai_cached_and_late_completion_does_not_replace_next_sentence(window, context, monkeypatch):
    # Exercise the independent notebook supplement with automatic explanations off.
    window.sentence_practice_view.notes.store.set_option("auto_explain", False)
    calls = []
    def translate(provider, text, **kw):
        calls.append((text, kw["previous"], kw["following"]))
        return TranslationResult("句型用法|Test|离线模拟", [])
    monkeypatch.setattr(DeepSeekTranslationProvider, "translate", translate)
    window._start_course_lesson(*LESSON, "manual")
    v = window.sentence_practice_view
    settle()
    first = v.current_sentence
    QTest.keyClicks(v.input_edit, first.text)
    settle()
    assert v.notes.isVisible() and not calls
    topic = v.notebook.topic
    v.notes.generate.click()
    v.notes.request()
    QTest.keyClick(v.input_edit, Qt.Key_Return)
    settle()
    QTest.keyClicks(v.input_edit, v.current_sentence.text)
    assert window._thread_pool.waitForDone(2000)
    settle()
    assert len(calls) == 1 and calls[0] == (first.normalized_text, "", "")
    assert not v.notes.current.ai and v.notes.current.number == 2
    store = v.notes.store
    old = store.notes(topic)[0]
    assert old.ai
    repeat = local_note(old.key, 1, old.text)
    store.save(topic, repeat)
    assert repeat.ai and repeat.rows == old.rows
    changed = local_note(old.key, 1, "Other text.")
    store.save(topic, changed)
    assert not store.save(topic, old, asynchronous=True)
    assert store.notes(topic)[0].text == "Other text."


def test_manual_daily_and_dictionary_phrase_share_membership(window, context, monkeypatch):
    window._show_vocabulary()
    page = window.vocabulary_page
    page.manual_word_input.setText("not responding")
    QTest.keyClick(page.manual_word_input, Qt.Key_Return)
    assert page.shelf.key() == "daily"
    assert len(WordBooks(context).rows("daily")) == 1
    monkeypatch.setattr(DeepSeekTranslationProvider, "translate",
                        lambda *a, **kw: TranslationResult("立即", []))
    window._open_dictionary_card()
    d = window.dictionary_card
    d.input.setPlainText("right away")
    d.lookup()
    assert window._thread_pool.waitForDone(2000)
    settle()
    assert d.save_word_button.isVisible() and d.save_word_button.text() == "收藏词组"
    d.save_word_button.click()
    settle()
    assert len(WordBooks(context).rows("daily")) == 2
    assert not d.save_word_button.isVisible()
    d.close()


def test_summary_links_library_backup_and_pdf(window, context, tmp_path):
    course = context.course_repository.get_course(LESSON[0])
    lesson = context.course_repository.get_lesson(*LESSON)
    topic = Topic("course:" + course.stable_key, course.title, lesson.stable_key, lesson.title)
    store = NoteStore(context.database)
    for i, line in enumerate(("The app is not responding.", "It is not responding."), 1):
        store.save(topic, local_note(str(i), i, line, "没有响应。"))
    assert summarize(store.notes(topic))["常用表达"][0][-1] == [1, 2]
    service = context.data_management_service
    backup = service.backup_database(tmp_path / "backups")
    store.save(topic, local_note("3", 3, "Leave it untouched."))
    service.restore_database(backup)
    assert len(store.notes(topic)) == 2
    review = ParagraphReview(context, LESSON, "Test.", 1.0, lambda *args: None)
    assert review.notes.body.font().styleStrategy() & QFont.NoSubpixelAntialias
    review.notes.open_line("line:2")
    assert "It is not responding" in review.notes.detail.text()
    review.notes.collapse.click()
    assert not store.option("summary") and store.option("sentence")
    window._show_vocabulary()
    window.vocabulary_page.set_section("notes")
    settle()
    page = window.vocabulary_page.notes_page
    assert page.isVisible() and "respond → responding" in page.viewer.toPlainText()
    out = tmp_path / "notes.pdf"
    export_book(out, topic.title, store.pages([topic]), label="学习笔记")
    pdf = QPdfDocument()
    assert pdf.load(str(out)) == QPdfDocument.Error.None_
    assert pdf.pageCount() > 0 and "respond" in pdf.getAllText(0).text()
    pdf.close()
    review.close()
