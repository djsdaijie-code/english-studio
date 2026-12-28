"""On-demand sentence notes through the regular article practice entry."""
import io
import json
import os
import urllib.request
from threading import Event

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.translation_provider import DeepSeekTranslationProvider, TranslationResult
from english_typing_trainer.ui.main_window import MainWindow


@pytest.fixture
def practice(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    ctx = build_app_context(data_dir=tmp_path / "data", credential_store=MemoryCredentialStore("test-only"),
                            tts_credential_store=MemoryCredentialStore())
    path = tmp_path / "影视对白.txt"
    path.write_text("You didn't have to. I'm good. My treat.", encoding="utf-8")
    article = ctx.article_library.import_txt_file(path, 500).article
    material = ctx.practice_service.load_practice_material(article.id)
    sentences = ctx.sentence_service.ensure_for_section(material.section_id)
    for line, chinese in zip(sentences, ["你太客气了。", "不用了，谢谢。", "我请客。"]):
        ctx.translation_service.prepare(line, provider="fixture", model="cached")
        ctx.translation_service.complete(line.sentence_hash, TranslationResult(chinese, []),
                                         provider="fixture", model="cached")
    window = MainWindow(ctx)
    plays = []
    monkeypatch.setattr(window, "_request_speech_internal", lambda text, *a, **kw: plays.append(text))
    window.resize(1280, 720)
    window.show()
    window._show_library()
    window.continue_button.click()
    app.processEvents()
    view = window.sentence_practice_view
    assert window.stack.currentWidget() is view
    try:
        yield window, view, plays
    finally:
        window.current_practice_saved = True
        window.close()
        ctx.database.close()


def _finish(view):
    QTest.keyClicks(view.input_edit, view.current_sentence.text)
    QApplication.processEvents()


def _settle(window):
    assert window._thread_pool.waitForDone(2000)
    for _ in range(5):
        QApplication.processEvents()
    assert not window.sentence_notes.pending


def test_explicit_notes_do_not_touch_translation_progress_or_audio(practice, monkeypatch):
    window, view, plays = practice
    calls = []

    def respond(self, sentence, **kwargs):
        calls.append((sentence, kwargs["previous"], kwargs["following"]))
        return TranslationResult("收下礼物时，这句话是在谢对方费心。", [])

    monkeypatch.setattr(DeepSeekTranslationProvider, "translate", respond)
    assert view.note_button.isHidden()
    QTest.keyClick(view.input_edit, Qt.Key_F2)
    _finish(view)
    assert not calls and view.translation_text.text() == "你太客气了。"
    assert plays == ["You didn't have to."]
    snapshot = view.current_snapshot()
    assert view.input_edit.hasFocus()
    QTest.mouseClick(view.note_button, Qt.LeftButton)
    _settle(window)
    assert "费心" in view.note_text.text() and view.note_text.isVisible()
    assert view.input_edit.hasFocus()
    assert view.current_snapshot().elapsed_active_seconds == snapshot.elapsed_active_seconds
    assert view.current_snapshot().position == snapshot.position
    QTest.keyClick(view.input_edit, Qt.Key_F2)
    assert not view.note_text.isVisible()
    window.sentence_notes._memory.clear()
    window.context.credential_store.delete()
    QTest.keyClick(view.input_edit, Qt.Key_F2)
    assert "费心" in view.note_text.text()
    assert calls == [("You didn't have to.", "", "")]
    assert view.translation_text.text() == "你太客气了。"
    assert window.context.translation_service.get(view.current_sentence.sentence_hash).chinese_translation == "你太客气了。"
    QTest.keyClick(view.input_edit, Qt.Key_Space)
    assert plays == ["You didn't have to."] * 2
    QTest.keyClick(view.input_edit, Qt.Key_Return)
    assert view.learning.current_index == 1 and view.input_edit.hasFocus()
    assert view.note_text.isHidden() and not view.note_text.text() and view.note_button.isHidden()
    assert window.context.database.connect().execute("SELECT count(*) FROM sentence_attempts").fetchone()[0] == 1


def test_inflight_dedup_and_late_answer(practice, monkeypatch):
    window, view, _ = practice
    release = Event()
    calls = []

    def respond(self, sentence, **kwargs):
        calls.append(sentence)
        assert release.wait(2)
        return TranslationResult("第一句的讲解", [])

    monkeypatch.setattr(DeepSeekTranslationProvider, "translate", respond)
    _finish(view)
    try:
        for _ in range(3):
            QTest.keyClick(view.input_edit, Qt.Key_F2)
        assert len(window.sentence_notes.pending) == 1
        QTest.keyClick(view.input_edit, Qt.Key_Return)
        _finish(view)
        assert view.translation_text.text() == "不用了，谢谢。"
    finally:
        release.set()
    _settle(window)
    assert calls == ["You didn't have to."]
    assert view.note_text.isHidden() and not view.note_text.text()
    assert view.translation_text.text() == "不用了，谢谢。"


def test_failure_retry_and_no_popups(practice, monkeypatch):
    window, view, _ = practice
    _finish(view)
    window.context.credential_store.delete()
    view.note_button.click()
    assert "密钥" in view.note_text.text()
    window.context.credential_store.set("test-only")

    def fail(*args, **kwargs):
        raise TimeoutError("details are private")

    monkeypatch.setattr(DeepSeekTranslationProvider, "translate", fail)
    view.note_button.click()
    _settle(window)
    assert "重试" in view.note_button.text() and "private" not in view.note_text.text()
    assert view.translation_text.text() == "你太客气了。" and view.input_edit.hasFocus()
    assert not QApplication.activeModalWidget()
    monkeypatch.setattr(DeepSeekTranslationProvider, "translate", lambda *a, **kw: TranslationResult("讲解已到", []))
    view.note_button.click()
    _settle(window)
    assert view.note_text.text() == "讲解已到"
    QTest.keyClick(view.input_edit, Qt.Key_Return)
    assert view.learning.current_index == 1


def test_request_is_single_sentence_and_output_is_plain_text(practice, monkeypatch):
    window, view, _ = practice
    calls = []
    note = "<b>只显示文字</b>" + "话里带着谢意。" * 62

    def transport(request, **kwargs):
        calls.append(json.loads(request.data))
        content = json.dumps({"translation": note, "key_expressions": []})
        response = {"choices": [{"message": {"content": content}}]}
        return io.BytesIO(json.dumps(response).encode())

    monkeypatch.setattr(urllib.request, "urlopen", transport)
    _finish(view)
    QTest.keyClick(view.input_edit, Qt.Key_F2)
    _settle(window)
    assert len(calls) == 1
    system, message = calls[0]["messages"]
    assert system["role"] == "system" and "不要补写前后剧情" in system["content"]
    assert message == {"role": "user", "content": "Current sentence: You didn't have to."}
    assert view.note_text.textFormat() == Qt.PlainText and view.note_text.text() == note
    assert view.note_text.height() >= view.note_text.heightForWidth(view.note_text.width())
    assert view.translation_scroll.verticalScrollBar().maximum() > 0
    for button in (view.note_button, view.next_button, view.copy_button):
        assert window.childAt(button.mapTo(window, button.rect().center())) is button


def test_course_notes_are_optional_and_hidden_translations_do_not_offer_notes(practice):
    window, view, _ = practice
    view._show_translation = False
    _finish(view)
    assert view.note_button.isHidden()
    view.start_course_practice(view.material, view.sentences, ("你好",), (), (), (), (), (), window.settings)
    view.material.article_title = "普通课程"
    _finish(view)
    assert view.note_button.isVisible() and view.translation_text.text() == "你好"
    assert view.note_text.isHidden() and not window.sentence_notes.pending
