from dataclasses import replace
import json

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.models.practice import PracticeMaterial
from english_typing_trainer.services.practice_feedback import ResultChange, record_result
from english_typing_trainer.typing_engine.session import TypingSession
from english_typing_trainer.ui.result_dialog import ResultDialog


@pytest.fixture
def database(tmp_path):
    ctx = build_app_context(data_dir=tmp_path / "data")
    yield ctx.database
    ctx.database.close()


def _run(database, text="Check the file.", *, speed=35, accuracy=88, start=0,
         mode="english", case=True, idle=3, course=("course", "lesson"), sentences=None,
         elapsed=12, complete=True):
    material = PracticeMaterial(None, "Test", None, 0, 1, text, practice_type="course_paragraph")
    session = TypingSession(text, speed_mode=mode, case_sensitive=case, start_position=start)
    for char in text[start:]:
        session.handle_character(char)
    snapshot = replace(session.snapshot(), elapsed_active_seconds=elapsed, wpm=speed,
                       cpm=speed * 5, accuracy=accuracy, is_complete=complete)
    return record_result(database, material, session, snapshot, course=course,
                         sentences=sentences, idle_seconds=idle)


def test_only_matching_complete_runs_compare_without_source_text(database):
    assert _run(database) is None
    assert _run(database, speed=32, accuracy=95) == ResultChange(-3, 7)
    assert _run(database, elapsed=.3) is None
    assert _run(database) is None
    assert _run(database, speed=40) == ResultChange(5, 0)
    conn = database.connect()
    rows = conn.execute("SELECT key, value FROM settings WHERE key LIKE 'practice_feedback_v2.%'").fetchall()
    assert len(rows) == 1 and "Check the file." not in str(tuple(rows[0]))
    assert conn.execute("SELECT COUNT(*) FROM practice_sessions").fetchone()[0] == 0
    previous = json.loads(rows[0]["value"])
    previous["session_id"] = 9999
    with database.transaction() as connection:
        connection.execute("UPDATE settings SET value=? WHERE key=?", (json.dumps(previous), rows[0]["key"]))
    assert _run(database) is None


@pytest.mark.parametrize("different", [
    dict(text="Check the files."), dict(course=("course", "lesson2")), dict(start=2),
    dict(case=False), dict(idle=0), dict(sentences=[]), dict(mode="chinese"),
    dict(elapsed=0.9), dict(complete=False),
])
def test_incompatible_runs_are_not_compared(database, different):
    assert _run(database) is None
    assert _run(database, **different) is None


def test_chinese_compares_hanzi_per_minute(database):
    assert _run(database, "开始练习。", mode="chinese") is None
    assert _run(database, "开始练习。", mode="chinese", speed=37) == ResultChange(10, 0)


@pytest.mark.parametrize("mode,unit,value", [("english", "WPM", "45.8"), ("chinese", "字/分钟", "76.4")])
def test_dialog_highlights_speed_and_accuracy_and_collapses_details(mode, unit, value):
    app = QApplication.instance() or QApplication([])
    session = TypingSession("再见。" if mode == "chinese" else "Bye.", speed_mode=mode)
    for char in session.content:
        session.handle_character(char)
    snap = replace(session.snapshot(), elapsed_active_seconds=7, wpm=45.8, cpm=76.4, accuracy=97.1)
    dialog = ResultDialog(session, snap, has_next_section=False, allow_retry_errors=True,
                          change=ResultChange(-1.1, 1.2), extra_lines=["统计详情"])
    dialog.show()
    app.processEvents()
    visible = {x.text() for x in dialog.findChildren(QLabel) if x.isVisible()}
    assert {unit, value, "准确率", "97.1%", f"比上次 -1.1 {unit}", "比上次 +1.2 个百分点"} <= visible
    assert "统计详情" not in visible
    assert not any("错" in b.text() for b in dialog.findChildren(QPushButton))
    dialog.details_button.click()
    assert any(x.text() == "统计详情" and x.isVisible() for x in dialog.findChildren(QLabel))
    dialog.close()


def test_subsecond_completion_does_not_suggest_zero_speed_or_restrict_restart():
    app = QApplication.instance() or QApplication([])
    session = TypingSession("Hi")
    session.handle_character("H")
    session.handle_character("i")
    dialog = ResultDialog(session, session.snapshot(), has_next_section=False)
    dialog.show()
    app.processEvents()
    labels = {x.text() for x in dialog.findChildren(QLabel) if x.isVisible()}
    assert {"WPM", "—", "100.0%"} <= labels
    assert not any("上次" in label for label in labels)
    next(b for b in dialog.findChildren(QPushButton) if b.text() == "再练一次").click()
    assert dialog.action == "restart"
