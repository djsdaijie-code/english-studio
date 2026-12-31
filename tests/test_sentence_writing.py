import os
from datetime import datetime, timedelta

import pytest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.courses.models import CourseMistake
from english_typing_trainer.database.manager import DatabaseManager
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.sentence_writing import WritingStore, compare, hints, structure
from english_typing_trainer.services.translation_provider import DeepSeekTranslationProvider, TranslationResult
from english_typing_trainer.ui.main_window import MainWindow

SOURCE = "The file closes when I click Export."
REVERSED = "When I click Export, the file closes."
COURSE, DAY = "ai-large-models", "ai-l1-u01-d01"


def test_compare_exact_order_alternative_and_unknown():
    assert compare("the file closes when I click export", SOURCE).kind == "match"
    assert compare(REVERSED, SOURCE).split == (REVERSED.index("the file"), SOURCE.index("when"))
    assert compare(SOURCE, REVERSED).kind == "reordered"
    assert compare("Open a new chat.", "Start a new chat.", ["Open a new chat."]).kind == "alternative"
    for answer in ("The file does not close when I click Export.", "The file shuts on export.",
                   "Export closes when I click the file.", "The file closed when I click Export."):
        result = compare(answer, SOURCE)
        assert result.kind == "unknown" and not result.accepted and result.mistake is None
    assert not compare("When the bus arrives I know.", "I know when the bus arrives.").accepted


def test_only_localize_reliable_error_preserve_order():
    for sentence in (SOURCE, REVERSED):
        bad = sentence.replace("closes", "close")
        result = compare(bad, SOURCE)
        assert not result.accepted and bad[slice(*result.mistake)] == "close"
        assert "closes" not in result.explanation
    assert compare("Two app close.", "Two app closes.").mistake is None
    error = CourseMistake("Send message when ready.", "特指这条消息时需加 the。")
    result = compare(error.incorrect, "Send the message when ready.", mistakes=[error])
    assert error.incorrect[slice(*result.mistake)] == "message"
    assert "the" not in result.explanation and "the" in result.solution


def test_partial_help():
    zh = "点击“导出”后，文件就关了。"
    result = hints(SOURCE, zh)
    assert [(h.chinese,h.word) for h in result] == [
        ("点击","click"), ("导出","Export"), ("文件","file"), ("关了","close")]
    for h in result:
        assert SOURCE.startswith(h.source, h.offset)
        assert zh.startswith(h.chinese, h.start)
    assert hints("This printer uses default settings.", "这台打印机使用默认设置。")[-1].word == "default settings"
    assert "___" in structure(SOURCE) and "closes" not in structure(SOURCE)


def test_stable_days_retry_queue_and_help_survive_database_reopen(tmp_path):
    today = datetime(2026, 6, 1, 11)
    def start():
        return WritingStore(DatabaseManager(tmp_path/"test.sqlite3"), lambda: today)
    store = start()
    right = compare(SOURCE, SOURCE)
    key = "course-stable-sentence-1"
    assert not store.record(key).level
    store.toggle(key)
    assert store.submit(key, SOURCE, right) == 3
    assert store.submit(key, SOURCE, right) == 1
    store.hint("two", "answer")
    store.hint("three", "word", "close")
    store.hint("three", "listen")
    store.db.close()
    store = start()
    assert store.record(key).queued and store.record(key).days == 1 and store.record(key).level == 3
    assert store.submit("two", SOURCE, right) == 1
    assert store.submit("three", SOURCE, right) == 2
    assert store.record("three").hints == {"word":1, "listen":1}
    assert store.submit("other", "I have an idea", compare("I have an idea", SOURCE)) == 0
    assert store.record("other").days == 0
    assert store.submit("other", SOURCE, right) == 1
    for n in (2, 3):
        today += timedelta(days=1)
        assert store.submit(key, SOURCE, right) == 3
        assert store.record(key).days == n
    assert store.record(key).level == 4
    store.toggle(key)
    assert not store.record(key).queued and store.record(key).attempts == 4
    today = today.replace(hour=23, minute=59)
    store.hint("midnight", "answer")
    today += timedelta(minutes=2)
    assert store.submit("midnight", SOURCE, right) == 1
    store.db.close()


@pytest.fixture
def writing(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    context = build_app_context(data_dir=tmp_path, credential_store=MemoryCredentialStore(),
                                tts_credential_store=MemoryCredentialStore())
    window = MainWindow(context)
    window.show()
    window._show_courses()
    view = window.sentence_practice_view
    audio = []
    monkeypatch.setattr(window, "_request_speech_internal", lambda *args, **kw: audio.append(args))
    window.course_page.lesson_rows[DAY].write.click()
    app.processEvents()
    try:
        yield window, view, view.writing, audio
    finally:
        window.current_practice_saved = True
        window.current_course_session = None
        window.close()
        app.processEvents()
        context.database.close()


def test_direct_answer_keys_and_separation(writing):
    w, v, p, audio = writing
    assert p.active and p.index == 0 and not audio and p.input.hasFocus()
    assert not v.vertical.isVisible() and not p.model.isVisible()
    typed = "Open a new chat."
    QTest.keyClicks(p.input, typed)
    assert not p.input.extraSelections() and not audio
    QTest.keyClick(p.input, Qt.Key_Return)
    assert p.comparing and p.draft.result.kind == "alternative" and p.store.record(p.key).level == 3
    assert p.hasFocus()
    p.my_audio.click()
    QTest.keyClick(p, Qt.Key_Space)
    assert audio[0][0] == typed and audio[0][3] is None
    assert audio[1][0] == p.reference and audio[1][3].item_stable_key == p.key
    QTest.keyClick(p, Qt.Key_F2)
    assert p.explanation.isVisible()
    p.queue.click()
    p.records.click()
    assert p.table.isVisible()
    p.scope.setCurrentIndex(2)
    assert not p.history and p.order == [0]
    assert not p.comparing and p.input.isVisible() and not p.input.toPlainText()
    QTest.keyClicks(p.input, p.reference)
    QTest.keyClick(p.input, Qt.Key_Return)
    assert p.draft.grade == 1
    QTest.keyClick(p, Qt.Key_Return)
    assert p.history
    assert v.session.position == 0 and not v.learning.attempts
    assert not w.current_course_session._started_item_keys


def test_word_hint_focus_draft_mode_and_pause(writing):
    w, v, p, audio = writing
    QTest.keyClicks(p.input, "Start chat")
    QTest.keyClick(p.input, Qt.Key_Left)
    cursor = p.input.textCursor().position()
    # Click the actual anchor on the Chinese prompt.
    c = p.prompt.textCursor()
    c.setPosition(p.links[0].start)
    pos = p.prompt.cursorRect(c).center()
    pos.setX(pos.x()+6)
    QTest.mouseClick(p.prompt.viewport(), Qt.LeftButton, pos=pos)
    assert p.draft.count == 1 and p.input.hasFocus()
    p.save_hint.click()
    assert p.save_hint.text() == "已加入"
    assert w.context.database.connect().execute(
        "SELECT contextual_meaning_zh FROM vocabulary_contexts WHERE item_stable_key=?", (p.key,)
    ).fetchone()[0] == p.draft.hint.chinese
    p.say_hint.click()
    p.pattern.click()
    p.listen.click()
    assert p.draft.count == 3 and len(audio) == 2 and p.input.textCursor().position() == cursor
    p.star.click()
    assert p.star.text() == "已收藏"
    QTest.keyClick(p.input, Qt.Key_Tab)
    assert v.notebook.editor.hasFocus()
    QTest.keyClick(v.notebook.editor, Qt.Key_Tab)
    assert p.input.hasFocus()
    v.begin_lookup()
    v.end_lookup()
    assert p.input.hasFocus()
    QTest.keyClick(p.input, Qt.Key_Escape)
    assert p.paused
    QTest.keyClick(p, Qt.Key_Escape)
    assert p.input.hasFocus()
    v.listen_button.click()
    assert v.listening.index == 0 and not v.listening.recording
    v.write_button.click()
    assert p.active and p.input.toPlainText() == "Start chat" and p.input.textCursor().position() == cursor
    assert v.session.position == 0
    p.answer.click()
    assert p.comparing and p.store.record(p.key).hints["answer"] == 1
    p.retry()
    QTest.keyClicks(p.input, p.reference)
    QTest.keyClick(p.input, Qt.Key_Return)
    assert p.draft.grade == 1


def test_moving_to_later_sentence_preserves_partial_typing_and_no_skip(writing):
    w, v, p, audio = writing
    v.return_typing.click()
    QTest.keyClicks(v.input_edit, "Sta")
    original = v.session
    v.write_button.click()
    QTest.keyClicks(p.input, p.reference)
    QTest.keyClick(p.input, Qt.Key_Return)
    QTest.keyClick(p, Qt.Key_Return)
    assert p.index == 1 and original.position == 3
    QTest.keyClicks(p.input, "Type")
    v.return_typing.click()
    assert v.learning.current_index == 1 and v.extra_typing
    QTest.keyClicks(v.input_edit, "Ty")
    v.write_button.click()
    assert p.index == 1 and p.input.toPlainText() == "Type"
    v.return_typing.click()
    assert v.resume_typing.isVisible()
    v.resume_typing.click()
    assert v.session is original and original.position == 3 and v.input_edit.toPlainText() == "Sta"
    assert len(w.current_course_session._started_item_keys)==1


def test_correction_unknown_and_retry_filter(writing):
    w, v, p, audio = writing
    p.reference = SOURCE
    p.input.setPlainText(REVERSED.replace("closes", "close"))
    QTest.keyClick(p.input, Qt.Key_Return)
    assert p.fix.isVisible() and not p.model.isVisible()
    assert [s.cursor.selectedText() for s in p.input.extraSelections()] == ["close"]
    p.input.setPlainText(REVERSED)
    QTest.keyClick(p.input, Qt.Key_Return)
    assert p.draft.grade == 2 and p.comparing
    p.retry()
    QTest.keyClicks(p.input, "The file shuts on export.")
    QTest.keyClick(p.input, Qt.Key_Return)
    assert p.ai.isVisible() and p.draft.grade == 0
    p.ai.click()
    assert "自行对照" in p.message.text()
    p.scope.setCurrentIndex(2)
    assert p.history and not p.order
    p.scope.setCurrentIndex(1)
    assert p.order and not p.history and not audio


def test_explicit_ai_comparison_is_advisory_and_scoped(writing, monkeypatch):
    import json
    w, v, p, audio = writing
    w.context.credential_store.set("mock")
    requests = []
    def mock_translate(provider, text, **_kwargs):
        requests.append(json.loads(text))
        return TranslationResult("两种说法都能表达这个意思。", [])
    monkeypatch.setattr(DeepSeekTranslationProvider, "translate", mock_translate)
    answer = "Begin a conversation."
    p.input.setPlainText(answer)
    p.confirm()
    assert p.ai.isVisible() and not requests
    p.ai.click()
    assert w._thread_pool.waitForDone(2500)
    QApplication.processEvents()
    assert requests == [{"题干":p.translation, "原句":p.reference, "学生表达":answer}]
    assert "AI 参考意见" in p.message.text() and p.store.record(p.key).days == 0


def test_fluent_filter_excludes_only_cross_day_mastery(writing):
    w, v, p, audio = writing
    first = p.key
    for day in (1, 2, 3):
        p.store.now = lambda: datetime(2026, 6, day, 12)
        p.store.submit(first, p.reference, compare(p.reference, p.reference))
    p.store.toggle(first)
    p.scope.setCurrentIndex(1)
    assert p.order == p.indices[1:] and p.index == 1
    p.scope.setCurrentIndex(2)
    assert p.order == [0] and p.key == first and p.store.record(first).level == 4
