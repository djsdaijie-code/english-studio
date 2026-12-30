from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from english_typing_trainer.models.practice import PracticeMaterial
from english_typing_trainer.models.sentence import ArticleSentence
from english_typing_trainer.models.settings import AppSettings
from english_typing_trainer.typing_engine.session import TypingSession
from english_typing_trainer.ui.practice_view import PracticeView
from english_typing_trainer.ui.sentence_practice_view import SentencePracticeView


@pytest.fixture()
def clock(monkeypatch):
    now = [0.0]
    monkeypatch.setattr("english_typing_trainer.typing_engine.session.monotonic", lambda: now[0])
    return now


@pytest.fixture()
def start(clock):
    app = QApplication.instance() or QApplication([])
    views = []

    def create(mode, timeout):
        material = PracticeMaterial(1, "练习", 1, 0, 1, "abc de")
        settings = AppSettings(idle_pause_seconds=timeout, translation_auto_on_demand=False)
        if mode == "continuous":
            view = PracticeView()
            view.start_practice(material, settings)
            view.set_translation_hints([(0, 6, "译文")], visible=True)
            snapshot = view.session.snapshot
        else:
            view = SentencePracticeView()
            sentences = [
                ArticleSentence(1, 1, 1, 0, "abc", "abc", "s1", 0, 3),
                ArticleSentence(2, 1, 1, 1, "de", "de", "s2", 4, 6),
            ]
            view.start_practice(material, sentences, settings)
            view.learning._clock = lambda: clock[0]
            snapshot = view.current_snapshot
        views.append(view)
        view.resize(1280, 720)
        view.show()
        app.processEvents()
        return view, snapshot

    yield create
    for view in views:
        view.close()
        view.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("mode", ["sentence", "continuous"])
@pytest.mark.parametrize("timeout", [0, 3, 5])
def test_delayed_timer_and_unaccepted_input_respect_idle_setting(start, clock, mode, timeout):
    view, snapshot = start(mode, timeout)
    clock[0] = 60
    QTest.keyClicks(view.input_edit, "a")
    hint = view.state_label if mode == "sentence" else view.hint_label
    assert "Esc" in hint.text()
    assert (f"{timeout} 秒" if timeout else "自动暂停已关闭") in hint.text()
    # No UI tick before the next key, as when the PC wakes from sleep.
    clock[0] = 90
    QTest.keyClicks(view.input_edit, "b")
    clock[0] = 99
    view._timer.timeout.emit()
    if timeout:
        status = view.state_label if mode == "sentence" else view.input_feedback_label
        assert "计时已暂停" in status.text()
    QTest.keyClick(view.input_edit, Qt.Key.Key_Shift)
    QTest.keyClick(view.input_edit, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    clock[0] = 100
    QTest.keyClick(view.input_edit, Qt.Key.Key_Backspace)
    clock[0] = 101
    QTest.keyClicks(view.input_edit, "bc")
    result = snapshot()
    assert result.elapsed_active_seconds == (timeout * 2 + 1 if timeout else 41)
    assert result.paused_seconds == 41 - result.elapsed_active_seconds
    assert result.correct_characters == 3
    assert result.wpm == pytest.approx(36 / result.elapsed_active_seconds)
    if timeout:
        assert view.session.timing_breakdown["idle_seconds"] == result.paused_seconds
        assert view.session.timing_breakdown["manual_paused_seconds"] == 0


@pytest.mark.parametrize("mode", ["sentence", "continuous"])
@pytest.mark.parametrize("trigger", ["escape", "deactivate", "button"])
def test_manual_resume_waits_for_next_edit(start, clock, mode, trigger):
    view, snapshot = start(mode, 0)
    QTest.keyClicks(view.input_edit, "a")
    clock[0] = 1
    if trigger == "escape":
        QTest.keyClick(view.input_edit, Qt.Key.Key_Escape)
    elif trigger == "button":
        QTest.mouseClick(view.pause_button, Qt.MouseButton.LeftButton)
    else:
        QApplication.sendEvent(view, QEvent(QEvent.Type.WindowDeactivate))
        QApplication.sendEvent(view, QEvent(QEvent.Type.WindowActivate))
    assert view.pause_button.text() == "继续"
    QTest.keyClicks(view.input_edit, "x")
    assert snapshot().position == 1
    clock[0] = 10
    if trigger == "button":
        QTest.mouseClick(view.pause_button, Qt.MouseButton.LeftButton)
    else:
        QTest.keyClick(view.input_edit, Qt.Key.Key_Escape)
    assert view.input_edit.hasFocus()
    clock[0] = 59
    assert snapshot().elapsed_active_seconds == 1
    QTest.keyClicks(view.input_edit, "b")
    clock[0] = 60
    QTest.keyClicks(view.input_edit, "c")
    assert snapshot().elapsed_active_seconds == 2
    assert snapshot().paused_seconds == 58
    assert view.session.timing_breakdown["manual_paused_seconds"] == 9
    assert view.session.timing_breakdown["idle_seconds"] == 49


def test_sentence_reading_and_next_prompt_are_separate_from_typing(start, clock):
    view, snapshot = start("sentence", 0)
    QTest.keyClicks(view.input_edit, "a")
    clock[0] = 2
    QTest.keyClicks(view.input_edit, "bc")
    clock[0] = 32
    QTest.keyClick(view.input_edit, Qt.Key.Key_Return)
    clock[0] = 52
    QTest.keyClicks(view.input_edit, "d")
    clock[0] = 53
    QTest.keyClicks(view.input_edit, "e")
    QTest.keyClick(view.input_edit, Qt.Key.Key_Return)
    clock[0] = 999
    assert snapshot().elapsed_active_seconds == 3
    assert snapshot().paused_seconds == 50
    assert snapshot().wpm == 20
    assert view.session.timing_breakdown["learning_seconds"] == 30
    assert view.session.timing_breakdown["idle_seconds"] == 20
    assert [attempt.active_seconds for attempt in view.learning.attempts] == [2, 1]


@pytest.mark.parametrize("label_name", ["translation_text", "expressions_label"])
def test_typing_from_selected_translation_keeps_first_key_and_excludes_reading(start, clock, label_name):
    view, snapshot = start("sentence", 0)
    label = getattr(view, label_name)
    QTest.keyClicks(QApplication.focusWidget(), "a")
    clock[0] = 1
    QTest.mouseClick(label, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert QApplication.focusWidget() is label
    label.setSelection(0, 2)
    if QApplication.platformName() == "offscreen":
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        assert QApplication.clipboard().text() == label.selectedText()
    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Backspace, Qt.KeyboardModifier.ControlModifier)
    clock[0] = 21
    assert label.hasSelectedText() and label.hasFocus()
    assert snapshot().position == 1
    assert snapshot().elapsed_active_seconds == 1
    QTest.keyClicks(QApplication.focusWidget(), "b")
    assert view.input_edit.hasFocus()
    assert view.input_edit.toPlainText() == "ab"
    clock[0] = 22
    QTest.mouseClick(label, Qt.MouseButton.LeftButton)
    clock[0] = 42
    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Backspace)
    assert view.input_edit.hasFocus()
    assert view.input_edit.toPlainText() == "a"
    clock[0] = 43
    QTest.keyClicks(QApplication.focusWidget(), "bc")
    QApplication.processEvents()
    assert label.height() > 0
    QTest.mouseClick(label, Qt.MouseButton.LeftButton)
    assert label.hasFocus()
    clock[0] = 73
    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Return)
    assert view.input_edit.hasFocus()
    assert view.learning.current_index == 1
    clock[0] = 83
    QTest.keyClicks(QApplication.focusWidget(), "d")
    assert view.input_edit.toPlainText() == "d"
    assert snapshot().elapsed_active_seconds == 3
    assert snapshot().paused_seconds == 80


def test_enter_from_original_text_advances_after_reading(start, clock):
    view, snapshot = start("sentence", 0)
    QTest.keyClicks(QApplication.focusWidget(), "ab")
    clock[0] = 2
    QTest.keyClicks(QApplication.focusWidget(), "c")
    QApplication.processEvents()
    QTest.mouseClick(view.text_browser.viewport(), Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert view.text_browser.hasFocus()
    clock[0] = 22
    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Return)
    assert view.input_edit.hasFocus()
    assert view.learning.current_index == 1
    clock[0] = 42
    QTest.keyClicks(QApplication.focusWidget(), "d")
    assert view.input_edit.toPlainText() == "d"
    assert snapshot().elapsed_active_seconds == 2
    assert snapshot().paused_seconds == 40


def test_continuous_translation_click_and_speech_pause_before_next_input(start, clock):
    view, snapshot = start("continuous", 0)
    QTest.keyClicks(view.input_edit, "a")
    clock[0] = 1
    QTest.mouseClick(view.translation_text, Qt.MouseButton.LeftButton)
    for t, action in [(11, view.translation_toggle.click), (21, lambda: view._request_speech(1.0))]:
        clock[0] = t
        QTest.keyClicks(view.input_edit, "b")
        clock[0] += 1
        action()
        QApplication.processEvents()
    clock[0] = 60
    assert view.input_edit.hasFocus()
    assert snapshot().elapsed_active_seconds == 3
    assert snapshot().paused_seconds == 57


def test_chinese_speed_uses_same_idle_clock_and_only_counts_hanzi(clock):
    session = TypingSession("你，好", speed_mode="chinese", idle_pause_seconds=3)
    session.handle_character("你")
    clock[0] = 30
    session.handle_character("，")
    clock[0] = 31
    session.handle_character("好")
    clock[0] = 999
    result = session.snapshot()
    assert result.elapsed_active_seconds == 4
    assert result.paused_seconds == 27
    assert result.accuracy == 100
    assert result.cpm == 30
    assert result.wpm == 0
