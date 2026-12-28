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
from english_typing_trainer.services.sentence_learning import SentenceLearningState
from english_typing_trainer.ui.practice_view import PracticeView
from english_typing_trainer.ui.sentence_practice_view import SentencePracticeView


@pytest.fixture(params=["continuous", "sentence"])
def practice(request, monkeypatch):
    app = QApplication.instance() or QApplication([])
    clock = [0.0]
    monkeypatch.setattr("english_typing_trainer.typing_engine.session.monotonic", lambda: clock[0])
    settings = AppSettings(idle_pause_seconds=0, translation_auto_on_demand=False)
    material = PracticeMaterial(1, "练习", 1, 0, 1, "abc")
    if request.param == "continuous":
        view = PracticeView()
        view.start_practice(material, settings)
        snapshot = view.session.snapshot
    else:
        view = SentencePracticeView()
        view.start_practice(material, [ArticleSentence(1, 1, 1, 0, "abc", "abc", "hash", 0, 3)], settings)
        view.learning._clock = lambda: clock[0]
        snapshot = view.current_snapshot
    view.show()
    app.processEvents()
    try:
        yield view, clock, snapshot
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_dictionary_return_only_restarts_speed_on_input(practice):
    view, clock, snapshot = practice
    QTest.keyClicks(view.input_edit, "a")
    clock[0] = 1
    view.begin_lookup()
    QApplication.sendEvent(view, QEvent(QEvent.Type.WindowDeactivate))
    view.text_browser.setFocus()
    clock[0] = 46
    view.end_lookup()
    QApplication.processEvents()
    assert view.input_edit.hasFocus()
    assert view.input_edit.toPlainText() == "a"
    assert view.session.position == 1
    clock[0] = 86
    assert snapshot().elapsed_active_seconds == 1
    QTest.keyClicks(view.input_edit, "b")
    clock[0] = 87
    QTest.keyClicks(view.input_edit, "c")
    result = snapshot()
    assert result.position == 3
    assert result.elapsed_active_seconds == 2
    assert result.paused_seconds == 85
    assert result.wpm == 18


def test_lookup_does_not_cancel_manual_pause(practice):
    view, clock, snapshot = practice
    QTest.keyClicks(view.input_edit, "a")
    clock[0] = 1
    QTest.keyClick(view.input_edit, Qt.Key.Key_Escape)
    view.begin_lookup()
    clock[0] = 60
    view.end_lookup()
    QTest.keyClicks(view.input_edit, "b")
    assert view.pause_button.text() == "继续"
    assert snapshot().position == 1
    assert snapshot().elapsed_active_seconds == 1
    QTest.keyClick(view.input_edit, Qt.Key.Key_Escape)
    QTest.keyClicks(view.input_edit, "b")
    assert snapshot().position == 2


def test_editor_blur_stops_timing_even_without_auto_idle(practice):
    view, clock, snapshot = practice
    QTest.keyClicks(view.input_edit, "a")
    clock[0] = 1
    view.text_browser.setFocus()
    clock[0] = 45
    view.input_edit.setFocus()
    clock[0] = 87
    QTest.keyClick(view.input_edit, Qt.Key.Key_Backspace)
    clock[0] = 89
    assert snapshot().position == 0
    assert snapshot().elapsed_active_seconds == 3
    assert snapshot().paused_seconds == 86


def test_lookup_keeps_sentence_translation_open():
    app = QApplication.instance() or QApplication([])
    view = SentencePracticeView()
    try:
        material = PracticeMaterial(1, "练习", 1, 0, 1, "ab cd")
        sentences = [
            ArticleSentence(1, 1, 1, 0, "ab", "ab", "first", 0, 2),
            ArticleSentence(2, 1, 1, 1, "cd", "cd", "next", 3, 5),
        ]
        view.start_practice(material, sentences, AppSettings(translation_auto_on_demand=False))
        view.show()
        app.processEvents()
        QTest.keyClicks(view.input_edit, "ab")
        view.begin_lookup()
        view.text_browser.setFocus()
        view.end_lookup()
        app.processEvents()
        assert view.learning.state == SentenceLearningState.LEARNING_PAUSED
        assert view.input_edit.hasFocus()
        assert view.input_edit.cursorWidth() == 0
        QTest.keyClick(view.input_edit, Qt.Key.Key_Return)
        assert view.learning.current_index == 1
        assert view.learning.state == SentenceLearningState.WAITING_FIRST_INPUT
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()
