from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.ui.main_window import MainWindow
from english_typing_trainer.ui.result_dialog import ResultDialog

COURSE = "ai-large-models"
LESSON = "ai-l1-u01-d01"
PARAGRAPH = "Please check the log.\nThen try again."


@pytest.fixture()
def window(tmp_path: Path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    ctx = build_app_context(data_dir=tmp_path / "data", credential_store=MemoryCredentialStore())
    win = MainWindow(ctx)
    win.show()
    app.processEvents()
    monkeypatch.setattr(ctx.course_learning_service, "get_typing_paragraph", lambda *_: PARAGRAPH)
    yield win
    win.current_practice_saved = True
    win.close()
    ctx.database.close()


def test_paragraph_from_result_restarts_and_returns_to_the_original_day(window, monkeypatch):
    actions = iter(["整段跟打", "再练一次", "返回"])
    clicked = []

    def choose(dialog):
        target = next(actions)
        button = next(b for b in dialog.findChildren(QPushButton) if b.text() == target)
        clicked.append(target)
        button.click()
        return dialog.result()

    monkeypatch.setattr(ResultDialog, "exec", choose)
    window._start_course_lesson(COURSE, LESSON, "review")
    progress = window.context.course_progress_service
    before = progress.get_lesson_progress(COURSE, LESSON)
    window._handle_course_session_completed(window.sentence_practice_view.current_snapshot())
    for _ in range(2):
        QApplication.processEvents()
        assert window.current_course_return == (COURSE, LESSON)
        assert window.current_course_session is None
        assert window.current_material.practice_type == "course_paragraph"
        view = window.practice_view
        assert view.session.content == PARAGRAPH
        assert view.session.position == 0
        for index, line in enumerate(PARAGRAPH.splitlines()):
            if index:
                QTest.keyClick(view.input_edit, Qt.Key.Key_Return)
            QTest.keyClicks(view.input_edit, line)
    assert clicked == ["整段跟打", "再练一次", "返回"]
    assert window.stack.currentWidget() is window.learning_content_page
    assert window.course_page.current_lesson_id == LESSON
    assert progress.get_lesson_progress(COURSE, LESSON) == before
    conn = window.context.database.connect()
    assert conn.execute("SELECT COUNT(*) FROM practice_sessions").fetchone()[0] == 0


def test_paragraph_can_exit_midway_without_persisting_or_enrolling(window):
    window.course_page.paragraph_requested.emit(COURSE, LESSON)
    QApplication.processEvents()
    assert window.stack.currentWidget() is window.practice_view
    QTest.keyClicks(window.practice_view.input_edit, "Please")
    window._leave_practice_view()
    assert window.current_material is None
    assert window.course_page.current_lesson_id == LESSON
    assert window.context.course_progress_service.get_enrollment(COURSE) is None
    conn = window.context.database.connect()
    assert conn.execute("SELECT COUNT(*) FROM practice_sessions").fetchone()[0] == 0


def test_selecting_a_word_never_copies_course_passage_or_advances_lesson(window, monkeypatch):
    window.settings.vocabulary_auto_enrich = False
    ctx = window.context
    item = ctx.course_capability_service.lesson_items(COURSE, LESSON)[0]
    passage = "Separate text. " + item.text
    monkeypatch.setattr(ctx.course_learning_service, "get_typing_paragraph", lambda *_: passage)
    window._start_course_paragraph(COURSE, LESSON)
    window._collect_selected_word("Separate", 0, 8)
    word = item.text.split()[0]
    offset = len("Separate text. ")
    window._collect_selected_word(word, offset, offset + len(word))
    rows = ctx.database.connect().execute("SELECT * FROM vocabulary_contexts ORDER BY id").fetchall()
    assert len(rows) == 2 and all(not row["source_sentence"] for row in rows)
    assert rows[1]["item_stable_key"] == item.ref.item_stable_key and rows[1]["start_offset"] == 0
    assert ctx.course_progress_service.get_enrollment(COURSE) is None


def test_missing_paragraph_keeps_normal_course_actions(window, monkeypatch):
    monkeypatch.setattr(window.context.course_learning_service, "get_typing_paragraph", lambda *_: None)
    window._start_course_lesson(COURSE, LESSON, "review")
    seen = []

    def inspect(dialog):
        seen.extend(button.text() for button in dialog.findChildren(QPushButton))
        return 0

    monkeypatch.setattr(ResultDialog, "exec", inspect)
    window._handle_course_session_completed(window.sentence_practice_view.current_snapshot())
    assert "整段跟打" not in seen
    assert "再练一次" in seen and "返回" in seen
