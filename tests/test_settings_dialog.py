"""Exercise the actual modal settings action without using personal credentials or files."""
import os
from dataclasses import replace
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.sentence_learning import SentenceLearningState
from english_typing_trainer.ui.main_window import MainWindow


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    ctx = build_app_context(data_dir=tmp_path / "local", credential_store=MemoryCredentialStore(),
                            tts_credential_store=MemoryCredentialStore())
    win = MainWindow(ctx)
    win.show()
    app.processEvents()
    monkeypatch.setattr(win, "_request_speech_internal", lambda *a, **k: None)
    try:
        yield win
    finally:
        if win.settings_dialog.isVisible():
            win.settings_dialog.discard()
        win.current_practice_saved = True
        win.close()
        win.deleteLater()
        app.processEvents()
        ctx.database.close()


def test_settings_navigation_cancel_save_and_close_prompt(window, monkeypatch):
    store = window.context.settings_service
    initial = replace(window.settings, fsrs_review_soft_limit=77, translation_prompt_version="local")
    window.settings = store.save_settings(initial)
    nav = window.nav_buttons
    nav[window.PAGE_COURSES].click()
    d, p = window.settings_dialog, window.settings_page
    nav[window.PAGE_SETTINGS].click()
    QApplication.processEvents()
    assert d.isVisible() and d.isModal() and d.shade.isVisible()
    assert nav[window.PAGE_COURSES].property("active") == "true"
    assert nav[window.PAGE_SETTINGS].property("active") == "false"
    assert window.stack.currentWidget() is window.course_page
    assert nav[window.PAGE_SETTINGS].y() > nav[window.PAGE_STATISTICS].geometry().bottom() + 30
    p.font_size_spin.setValue(23)
    p.tabs[1].click()
    p.target_wpm_spin.setValue(72)
    p.tabs[2].click()
    p.fsrs_new_cards_combo.setCurrentIndex(0)
    p.tabs[0].click()
    assert p.font_size_spin.value() == 23 and store.get_settings() == initial
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Cancel)
    p.close_button.click()
    assert d.isVisible() and p.dirty()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Discard)
    QTest.keyClick(d, Qt.Key_Escape)
    assert not d.isVisible() and not d.shade.isVisible() and store.get_settings() == initial
    window._show_settings()
    assert p.font_size_spin.value() == initial.font_size
    p.theme_combo.setCurrentIndex(1)
    p.cancel_button.click()
    assert not d.isVisible() and store.get_settings() == initial
    nav[window.PAGE_SETTINGS].click()
    p.theme_combo.setCurrentIndex(1)
    p.tabs[1].click()
    p.target_wpm_spin.setValue(71)
    p.tabs[2].click()
    p.audio_preference.setCurrentIndex(1)
    p.tabs[3].click()
    p.tts_speed_combo.setCurrentIndex(0)
    p.tabs[4].click()
    p.save_button.click()
    assert not d.isVisible() and window.stack.currentWidget() is window.course_page
    assert store.get_settings() == replace(initial, theme="dark", target_wpm=71,
                                           vocabulary_audio_preference="minimax", tts_speed=.8)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_tabs_small_and_large(window, theme):
    window.settings.theme = theme
    window._apply_settings()
    window._show_settings()
    p, d = window.settings_page, window.settings_dialog
    assert [t.text() for t in p.tabs] == ["通用", "打字练习", "单词复习", "AI 服务", "数据管理"]
    for width, height in [(520, 355), (780, 720)]:
        d.resize(width, height)
        for i, tab in enumerate(p.tabs):
            QTest.mouseClick(tab, Qt.LeftButton)
            QApplication.processEvents()
            section = p.scroll_area
            assert p.pages.currentIndex() == i
            assert all(p.rect().contains(t.geometry()) for t in p.tabs)
            assert section.horizontalScrollBar().maximum() == 0
            bar = section.verticalScrollBar()
            if width == 520:
                assert bar.maximum() > 0
            before = p.save_button.pos()
            bar.setValue(bar.maximum())
            QApplication.processEvents()
            assert p.save_button.pos() == before
            assert all(b.isVisible() and p.rect().contains(b.geometry()) for b in (p.save_button, p.cancel_button))


def start_practice(w, mode):
    if mode == "course":
        w._start_course_lesson("ai-large-models", "ai-l1-u01-d01", "manual")
    else:
        a = w.context.article_library.import_pasted_english("Practice", "Five words. One more.").article
        w._set_practice_mode(mode)
        w._begin_practice(w.context.practice_service.load_practice_material(a.id))
    QApplication.processEvents()
    v = w.stack.currentWidget()
    assert not w.sidebar.isVisible()
    v.input_edit.setFocus()
    return v


def shortcut(w, field):
    QTest.keyClick(field, Qt.Key_Comma, Qt.ControlModifier)
    QApplication.processEvents()
    assert w.settings_dialog.isVisible()


@pytest.mark.parametrize("mode", ["continuous", "sentence", "course"])
def test_shortcut_freezes_time_and_preserves_progress(window, mode, monkeypatch):
    clock = [10.]
    monkeypatch.setattr("english_typing_trainer.typing_engine.session.monotonic", lambda: clock[0])
    tracker = window.context.learning_time_tracker
    tracker.monotonic_clock = lambda: clock[0]
    v = start_practice(window, mode)
    if mode != "continuous":
        v.learning._clock = lambda: clock[0]
    session, course = v.session, window.current_course_session
    snapshot = session.snapshot if mode == "continuous" else v.current_snapshot
    edit = v.input_edit
    QTest.keyClicks(edit, session.content[:3])
    cursor = edit.textCursor()
    cursor.setPosition(1)
    edit.setTextCursor(cursor)
    typed = edit.toPlainText()
    assert session.position == 3 and tracker.active
    clock[0] += 1
    shortcut(window, edit)
    clock[0] += 70
    window._track_learning_activity("audio_finished")
    window._tick_learning_time()
    assert not tracker.active and snapshot().elapsed_active_seconds == pytest.approx(1)
    window.settings_page.font_size_spin.setValue(22)
    window.settings_page.save_button.click()
    QApplication.processEvents()
    assert window.stack.currentWidget() is v and not window.sidebar.isVisible()
    assert window.current_course_session is course and v.session is session
    assert session.position == 3 and edit.toPlainText() == typed
    assert edit.hasFocus() and edit.textCursor().position() == 1
    assert tracker.active and tracker.last_activity_monotonic == clock[0] - 1
    clock[0] += 1
    assert snapshot().elapsed_active_seconds == pytest.approx(2)
    QTest.keyClicks(edit, session.content[3])
    assert session.position == 4
    QTest.keyClick(edit, Qt.Key_Escape)
    assert v.pause_button.text() == "继续"
    shortcut(window, edit)
    clock[0] += 20
    window.settings_page.cancel_button.click()
    QApplication.processEvents()
    assert not tracker.active and v.pause_button.text() == "继续"
    assert session.position == 4 and snapshot().elapsed_active_seconds == pytest.approx(2)
    assert edit.hasFocus()


def test_translation_and_notebook_keep_focus(window):
    v = start_practice(window, "sentence")
    QTest.keyClicks(v.input_edit, v.current_sentence.text)
    assert v.learning.state == SentenceLearningState.LEARNING_PAUSED
    editor = v.notebook.editor
    editor.setFocus()
    QTest.keyClicks(editor, "notes")
    cursor = editor.textCursor()
    cursor.setPosition(2)
    editor.setTextCursor(cursor)
    shortcut(window, editor)
    window.settings_page.cancel_button.click()
    QApplication.processEvents()
    assert v.learning.state == SentenceLearningState.LEARNING_PAUSED
    assert editor.hasFocus() and editor.textCursor().position() == 2
    assert "notes" in editor.toPlainText()
    v.input_edit.setFocus()
    QTest.keyClick(v.input_edit, Qt.Key_Return)
    assert v.learning.current_index == 1


def test_credentials_are_separate_and_masked(window, monkeypatch):
    notices = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: notices.append(args[1]))
    window._show_settings()
    p = window.settings_page
    p.tabs[3].click()
    p.key_menus[0].click()
    p.api_key_input.setText("offline-fixture-1234")
    assert p.api_key_input.displayText() != p.api_key_input.text()
    p.save_button.click()
    assert window.settings_dialog.isVisible() and notices and not window.context.credential_store.get()
    p.save_api_key_button.click()
    assert p.api_key_status.text().endswith("1234") and "fixture" not in p.api_key_status.text()
    p.key_menus[1].click()
    p.tts_api_key_input.setText("temporary")
    p.cancel_button.click()
    assert window.context.credential_store.get() and not window.context.tts_credential_store.get()
    assert not p.pending_key()
    window._show_settings()
    p.tabs[3].click()
    p.key_menus[0].click()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Cancel)
    p.delete_api_key_button.click()
    assert window.context.credential_store.get()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Yes)
    p.delete_api_key_button.click()
    assert not window.context.credential_store.get()


def test_preview_and_connection_probes_use_draft_options_only(window, monkeypatch):
    from english_typing_trainer.ui import main_window

    history, played = [], []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: history.append(args[2]))
    monkeypatch.setattr(main_window.DeepSeekTranslationProvider, "test_connection",
                        lambda provider: history.append(provider.model))
    monkeypatch.setattr(main_window.MiniMaxTTSProvider, "synthesize",
                        lambda provider, request: history.append(request))
    cache = window.context.tts_service
    monkeypatch.setattr(cache, "get_cached", lambda r: SimpleNamespace(file_path=r.voice_id))
    window._preview_audio = SimpleNamespace(toggle=played.append, stop=lambda: played.append("stop"))
    window.context.credential_store.set("fixture")
    window.context.tts_credential_store.set("fixture")
    window._show_settings()
    p = window.settings_page
    p.tabs[3].click()
    p.translation_model_combo.setCurrentIndex(1)
    p.tts_model_combo.setCurrentIndex(1)
    p.tts_voice_combo.setCurrentIndex(1)
    p.tts_speed_combo.setCurrentIndex(2)
    for b in [p.test_api_button, p.test_tts_button, p.preview_voice_button]:
        b.click()
        assert window._thread_pool.waitForDone(3000)
        QApplication.processEvents()
        assert b.isEnabled() and not window._settings_tasks
    assert history[0] == "deepseek-v4-pro" and history[2].model == "speech-2.8-turbo"
    assert history[2].speed == 1.2 and played == [history[2].voice_id]
    p.preview_voice_button.click()
    p.cancel_button.click()
    assert window._thread_pool.waitForDone(3000)
    QApplication.processEvents()
    assert played == [history[2].voice_id, "stop"]
    assert window.context.settings_service.get_settings().tts_speed == 1.0


def test_voice_preference_skips_dictionary_when_requested(window, monkeypatch):
    from english_typing_trainer.services import dictionary_provider

    requested = []
    monkeypatch.setattr(window, "_request_speech", lambda *args: requested.append(args))
    monkeypatch.setattr(dictionary_provider, "parse_dictionary_payload", lambda *_: pytest.fail("dictionary used"))
    window.settings.vocabulary_audio_preference = "minimax"
    entry = SimpleNamespace(display_word="practice", normalized_word="practice", dictionary_payload=[{}])
    window._play_word_from_learning(entry, None)
    assert requested == [("practice", window.settings.tts_speed)]


def test_restore_protected_during_active_lesson(window, monkeypatch):
    calls = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: calls.append(args[1]))
    v = start_practice(window, "course")
    shortcut(window, v.input_edit)
    p = window.settings_page
    p.tabs[4].click()
    p.restore_database_button.click()
    assert calls == ["正在练习"] and window.stack.currentWidget() is v
    p.cancel_button.click()


def test_drag_and_resize_handles(window):
    from PySide6.QtCore import QPoint

    window._show_settings()
    d = window.settings_dialog
    QApplication.processEvents()
    old = d.pos()
    header = d.page.header
    start = header.rect().center()
    delta = QPoint(20, 18)
    QTest.mousePress(header, Qt.LeftButton, pos=start)
    QTest.mouseMove(header, start + delta)
    QTest.mouseRelease(header, Qt.LeftButton, pos=start)
    assert d.pos() == old + delta
    assert d.grip.isVisible() and d.rect().contains(d.grip.geometry())
    size = d.size()
    corner = d.grip.rect().center()
    QTest.mousePress(d.grip, Qt.LeftButton, pos=corner)
    QTest.mouseMove(d.grip, corner - delta)
    QTest.mouseRelease(d.grip, Qt.LeftButton, pos=corner)
    QApplication.processEvents()
    assert d.width() < size.width() and d.height() < size.height()


def test_restore_requires_confirmation_and_blocks_dictionary_work(window, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    window._show_settings()
    p = window.settings_page
    p.tabs[4].click()
    manager = window.context.data_management_service
    path = manager.backup_database()
    notices = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(path), ""))
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: QMessageBox.Cancel)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: notices.append(args[1]))
    monkeypatch.setattr(manager, "restore_database", lambda *_: pytest.fail("unexpected restore"))
    p.restore_database_button.click()
    assert not notices
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: QMessageBox.Yes)
    monkeypatch.setattr(window, "dictionary_card", SimpleNamespace(_workers={"busy"}), raising=False)
    p.restore_database_button.click()
    assert notices == ["后台任务进行中"]
    monkeypatch.delattr(window, "dictionary_card")


def test_free_practice_holds_pending_advance(window):
    page = window.word_learning_page
    window.stack.setCurrentWidget(page)
    QApplication.processEvents()
    page.input.setFocus()
    page.advance_timer.start()
    shortcut(window, page.input)
    assert not page.advance_timer.isActive()
    window.settings_page.cancel_button.click()
    assert page.advance_timer.isActive()
    page.advance_timer.stop()
