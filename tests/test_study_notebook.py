from pathlib import Path
import sqlite3

import pytest
from PySide6.QtCore import Qt
from PySide6.QtPdf import QPdfDocument
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.study_notebook import CourseDraftStore, NotebookStore, Topic
from english_typing_trainer.services.study_words import study_words
from english_typing_trainer.ui.main_window import MainWindow
from english_typing_trainer.ui.notebook_pdf import export_book
from english_typing_trainer.ui.paragraph_review import course_translation
from english_typing_trainer.ui.result_dialog import ResultDialog


COURSE = "ai-large-models"
LESSON = "ai-l1-u01-d01"
BOOK = Topic("course:a", "课程一", "lesson:1", "保存原件")


@pytest.fixture()
def context(tmp_path):
    app = QApplication.instance() or QApplication([])
    ctx = build_app_context(data_dir=tmp_path / "data", credential_store=MemoryCredentialStore())
    yield ctx
    ctx.database.close()
    app.processEvents()


@pytest.fixture()
def window(context, monkeypatch):
    win = MainWindow(context)
    win.resize(1280, 720)
    win.settings.vocabulary_auto_enrich = False
    win.show()
    win.sentence_practice_view.content_preparation_requested.disconnect()
    monkeypatch.setattr(win, "_request_speech_internal", lambda *a, **kw: None)
    win._start_course_lesson(COURSE, LESSON, "manual")
    QApplication.processEvents()
    yield win
    win.current_practice_saved = True
    win.close()
    win.deleteLater()
    QApplication.processEvents()


def test_pages_backup_restore_and_conflicts(context, tmp_path):
    store = NotebookStore(context.database)
    assert store.books() == {}
    page = store.save(BOOK, None, "first")
    store.save(BOOK, page, "corrected")
    store.save(BOOK, page, "second window")
    assert [p.text for p in store.pages(BOOK.book)] == ["corrected", "second window"]
    other = Topic("course:b", "课程二", BOOK.lesson, BOOK.subtitle)
    store.save(other, None, "独立草稿")
    service = context.data_management_service
    backup = service.backup_database(tmp_path / "backup")
    store.save(BOOK, None, "later")
    service.restore_database(backup)
    assert [p.text for p in store.pages(BOOK.book)] == ["corrected", "second window"]
    assert store.pages(other.book)[0].text == "独立草稿"


def test_pdf_contains_whole_book_and_continuations(context, tmp_path: Path):
    store = NotebookStore(context.database)
    store.save(BOOK, None, "多次练习\n" + ("draft " * 1600) + "\nEndOne")
    store.save(BOOK, None, "FinalPage")
    path = tmp_path / "book.pdf"
    export_book(path, BOOK.title, store.pages(BOOK.book))
    doc = QPdfDocument()
    doc.load(str(path))
    assert doc.status() == QPdfDocument.Status.Ready
    assert doc.pageCount() > 2
    assert "EndOne" in doc.getAllText(doc.pageCount() - 2).text()
    assert "FinalPage" in doc.getAllText(doc.pageCount() - 1).text()
    doc.close()


def test_drafts_do_not_consume_practice_keys_or_active_time(window):
    view = window.sentence_practice_view
    book = view.notebook
    now = [0.0]
    view.learning._clock = lambda: now[0]
    text = view.current_sentence.text
    QTest.keyClicks(view.input_edit, text[:2])
    now[0] = 1
    QTest.keyClick(view.input_edit, Qt.Key_Tab)
    assert book.editor.hasFocus()
    QTest.keyClicks(book.editor, "draft draft")
    QTest.keyClick(book.editor, Qt.Key_Return)
    saved = QSignalSpy(book.timer.timeout)
    assert saved.wait(3000)
    assert not book.dirty and book.store.pages(book.topic.book)[0].text == "draft draft\n"
    now[0] = 81
    QTest.keyClick(book.editor, Qt.Key_Tab)
    assert view.input_edit.hasFocus() and view.input_edit.toPlainText() == text[:2]
    QTest.keyClicks(view.input_edit, text[2:])
    assert view.current_snapshot().elapsed_active_seconds == 1
    assert view.current_snapshot().error_keystrokes == 0
    QTest.keyClick(view.input_edit, Qt.Key_Tab)
    QTest.keyClicks(book.editor, "more words")
    QTest.keyClick(book.editor, Qt.Key_Return)
    assert view.learning.current_index == 0 and view.translation_scroll.isVisible()
    QTest.keyClick(book.editor, Qt.Key_Tab)
    QTest.keyClick(view.input_edit, Qt.Key_Return)
    assert view.learning.current_index == 1
    assert book.editor.toPlainText() == "draft draft\nmore words\n"


def test_article_pages_still_flush_before_switch(window, monkeypatch):
    book = window.sentence_practice_view.notebook
    db = window.context.database
    initial = Topic("article:77", "文章", "section1", "第一节")
    book.open_topic(db, initial)
    book.editor.setPlainText("one")
    book.new.click()
    book.editor.setPlainText("two")
    book.prev.click()
    assert book.editor.toPlainText() == "one"
    book.next.click()
    assert book.editor.toPlainText() == "two"
    book.open_topic(db, Topic(initial.book, initial.title, "another", "第二节"))
    assert not book.editor.toPlainText()
    book.editor.setPlainText("three")
    book.open_topic(db, Topic("article:78", "另一篇文章", "section1", "第一节"))
    assert not book.editor.toPlainText()
    book.editor.setPlainText("四")
    book.open_topic(db, initial)
    assert book.editor.toPlainText() == "two"
    assert len(book.pages) == 3
    book.editor.setPlainText("keep")
    def fail(*_):
        raise sqlite3.OperationalError("busy")
    monkeypatch.setattr(book.store, "save", fail)
    assert not book.open_topic(db, BOOK)
    assert book.dirty and book.editor.toPlainText() == "keep"
    monkeypatch.undo()
    assert book.flush()


def test_word_controls_and_paragraph_retry_do_not_duplicate_attempts(window, monkeypatch):
    view = window.sentence_practice_view
    sounds = []
    monkeypatch.setattr(window, "_request_speech_internal", lambda *args, **kwargs: sounds.append(args))
    QTest.keyClicks(view.input_edit, view.current_sentence.text)
    QApplication.processEvents()
    assert view.note_button.isVisible() and not window.sentence_notes.pending
    assert not view.review.paragraph
    play, star = view.review.buttons[0]
    QTest.mouseClick(play, Qt.LeftButton)
    assert sounds[-1][0] == view.review.words[0].text and sounds[-1][3] is None
    QTest.mouseClick(star, Qt.LeftButton)
    QTest.mouseClick(star, Qt.LeftButton)
    assert star.text() == "★" and not window.vocabulary_quick_access.added_popup.isVisible()
    assert view.input_edit.hasFocus()
    assert window.context.database.connect().execute("SELECT COUNT(*) FROM vocabulary_entries").fetchone()[0] == 1
    view.review_indices = {1}
    QTest.keyClick(view.input_edit, Qt.Key_Return)
    passage = view.current_sentence.text
    QTest.keyClicks(view.input_edit, passage)
    assert view.review.paragraph and not view.review.buttons
    assert not view.translation_body.isVisible() and not view.note_button.isVisible()
    view.whole_translation.click()
    assert view.translation_body.isVisible()
    original = view.session
    attempts = QSignalSpy(view.attempt_completed)
    view.again.click()
    QTest.keyClicks(view.input_edit, passage)
    QTest.keyClick(view.input_edit, Qt.Key_Return)
    assert view.session is original and attempts.count() == 0
    assert view.learning.current_index == 2


def test_saved_only_with_local_senses_and_offsets(context):
    text = "Leave the original file untouched."
    words = study_words(text, translation="原文件保持原样。", core=("original file",))
    assert [w.meaning for w in words if w.highlight] == ["原始的", "未改动的"]
    assert not any(w.highlight for w in study_words(text, context.database, paragraph=True))
    context.vocabulary_learning_service.collect_dictionary_word("freeze", "卡住", "", "")
    text = "It freezes,then I restart."
    words = study_words(text, context.database, paragraph=True)
    assert [w.meaning for w in words if w.highlight] == ["卡住"]
    assert all(text[w.start:w.end] == w.text for w in words)
    with context.database.transaction() as conn:
        conn.execute("UPDATE vocabulary_learning_state SET status='mastered'")
    assert not any(w.highlight for w in study_words(text, context.database, paragraph=True))


def test_standalone_paragraph_shares_pages_and_local_translation(window, monkeypatch):
    ctx = window.context
    window.sentence_practice_view.notebook.editor.setPlainText("from lesson")
    items = ctx.course_capability_service.lesson_items(COURSE, LESSON)
    text = " ".join(item.text for item in items[:2])
    assert course_translation(ctx, (COURSE, LESSON), text)
    assert not course_translation(ctx, (COURSE, LESSON), text + " Another line.")
    monkeypatch.setattr(ctx.course_learning_service, "get_typing_paragraph", lambda *_: text)
    window._start_course_paragraph(COURSE, LESSON)
    QApplication.processEvents()
    view = window.practice_view
    assert view.notebook.editor.toPlainText() == "from lesson"
    QTest.keyClick(view.input_edit, Qt.Key_Tab)
    QTest.keyClicks(view.notebook.editor, " extra")
    QTest.keyClick(view.notebook.editor, Qt.Key_Tab)
    assert view.session.position == 0
    dialogs = []
    def inspect(dialog):
        dialogs.append(dialog.review.review.paragraph)
        dialog.reject()
    monkeypatch.setattr(ResultDialog, "exec", inspect)
    QTest.keyClicks(view.input_edit, text)
    assert dialogs == [True]


def test_day_conversion_keeps_originals_backup_order_and_revisions(context, monkeypatch):
    db = context.database
    old = NotebookStore(db)
    other = Topic(BOOK.book, BOOK.title, "other", "第二天")
    article = Topic("article:123", "普通文章", "one", "第 1 段")
    old.save(BOOK, None, "first\n第二行")
    old.save(other, None, "other")
    old.save(BOOK, None, "last")
    old.save(article, None, "article")
    drafts = CourseDraftStore(db)
    with monkeypatch.context() as m:
        def failed(*args):
            raise OSError("full")
        m.setattr(db, "backup_to", failed)
        with pytest.raises(OSError):
            drafts.prepare()
        assert not db.connect().execute("SELECT 1 FROM sqlite_master WHERE name='course_drafts'").fetchone()
    drafts.prepare()
    drafts.prepare()
    backups = list((db.db_path.parent / "backups").glob("before-course-drafts-*.db"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as check:
        assert check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert check.execute("SELECT count(*) FROM study_notebook_pages").fetchone()[0] == 4
        assert not check.execute("SELECT 1 FROM sqlite_master WHERE name='course_drafts'").fetchone()
    assert [p.text for p in old.pages(BOOK.book)] == ["first\n第二行", "other", "last"]
    assert not drafts.pages(article.book) and old.pages(article.book)[0].text == "article"
    assert len(drafts.pages(BOOK.book)) == 2
    day = drafts.day(BOOK.book, BOOK.lesson)
    assert day.text == "first\n第二行\n\n────────────\n\nlast"
    assert drafts.day(other.book, other.lesson).text == "other"
    saved = drafts.save(BOOK, day, "edited", 4, 0)
    with pytest.raises(sqlite3.IntegrityError):
        drafts.save(BOOK, day, "stale", 4, 0)
    assert drafts.day(BOOK.book, BOOK.lesson) == saved
    context.data_management_service.restore_database(backups[0])
    drafts.prepare()
    assert drafts.day(BOOK.book, BOOK.lesson).text == day.text


def choose_day(book, index):
    book.days.setCurrentIndex(index)
    book.days.activated.emit(index)
    QApplication.processEvents()


def test_course_scroll_cursor_browse_return_and_failure(window, monkeypatch):
    view = window.sentence_practice_view
    book = view.notebook
    assert book.isHidden()
    view.draft_button.click()
    QApplication.processEvents()
    assert book.isVisible()
    initial = book.topic
    assert book.days.count() == 56 and book.days.currentText().startswith("Day 01")
    assert all(x.isHidden() for x in (book.new, book.prev, book.next, book.number, book.history, book.back_today))
    QTest.keyClicks(view.input_edit, view.current_sentence.text[:2])
    text = "abc 词汇\n" * 180
    book.editor.setPlainText(text)
    cursor = book.editor.textCursor()
    cursor.setPosition(423)
    book.editor.setTextCursor(cursor)
    book.editor.verticalScrollBar().setValue(50)
    choose_day(book, 1)
    assert not book.editor.toPlainText() and book.back_today.isVisible()
    assert book.displayed.lesson != initial.lesson and book.topic == initial
    assert book.days.itemIcon(1).isNull() and not book.days.itemIcon(0).isNull()
    book.editor.setPlainText("second day")
    book.back_today.click()
    QApplication.processEvents()
    assert book.days.currentIndex() == 0 and book.back_today.isHidden()
    assert book.editor.toPlainText() == text and book.editor.textCursor().position() == 423
    assert book.editor.verticalScrollBar().value() == 50
    assert view.input_edit.toPlainText() == view.current_sentence.text[:2]
    book.editor.verticalScrollBar().setValue(23)
    assert book.flush()
    saved = book.store.day(initial.book, initial.lesson)
    assert saved.scroll == 23 and saved.revision == 1
    assert book.open_topic(window.context.database, initial)
    assert book.editor.verticalScrollBar().value() == 23
    choose_day(book, 1)
    assert book.editor.toPlainText() == "second day"
    book.editor.setPlainText("keep this")
    def fail(*args):
        raise sqlite3.OperationalError("busy")
    with monkeypatch.context() as m:
        m.setattr(book.store, "save", fail)
        choose_day(book, 2)
        assert book.days.currentIndex() == 1
        assert book.dirty and book.editor.toPlainText() == "keep this"
    assert book.flush() and len(book.store.pages(initial.book)) == 2


def test_course_export_uses_displayed_day_or_course_order(window, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog
    book = window.sentence_practice_view.notebook
    choose_day(book, 2)
    book.editor.setPlainText("ThirdDay")
    choose_day(book, 0)
    book.editor.setPlainText("FirstDay")
    choose_day(book, 1)
    book.editor.setPlainText("SecondDay\n" * 100 + "LastLine")
    assert book.export.menu().actions() == [book.export_day, book.export_course]
    for action, name in ((book.export_day, "day"), (book.export_course, "course")):
        path = tmp_path / (name + ".pdf")
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
        action.trigger()
        doc = QPdfDocument()
        doc.load(str(path))
        assert doc.status() == QPdfDocument.Status.Ready and doc.pageCount() > 1
        result = "\n".join(doc.getAllText(i).text() for i in range(doc.pageCount()))
        assert "SecondDay" in result and "LastLine" in result
        if name == "day":
            assert "FirstDay" not in result and "ThirdDay" not in result
        else:
            assert result.index("FirstDay") < result.index("SecondDay") < result.index("ThirdDay")
        doc.close()


def test_cross_course_return_does_not_change_active_lesson(window):
    b = window.sentence_practice_view.notebook
    initial = b.topic
    b.editor.setPlainText("original")
    b.open_topic(window.context.database, BOOK)
    b.editor.setPlainText("different course")
    b.open_topic(window.context.database, initial)
    index = b.books.findData(BOOK.book)
    assert index >= 0
    b.books.setCurrentIndex(index)
    b.books.activated.emit(index)
    assert b.topic == initial and b.displayed == BOOK and b.editor.toPlainText() == "different course"
    b.editor.setPlainText("edited")
    b.back_today.click()
    assert b.displayed == initial and b.editor.toPlainText() == "original"
    assert b.store.day(BOOK.book, BOOK.lesson).text == "edited"
