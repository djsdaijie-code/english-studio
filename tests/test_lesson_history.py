"""Integration checks for lesson counts, separate from sentence attempts."""
from contextlib import contextmanager
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.ui.main_window import MainWindow

COURSE = "ai-large-models"
ONE = "ai-l1-u01-d01"
TWO = "ai-l1-u01-d02"


def context(path):
    return build_app_context(data_dir=path, credential_store=MemoryCredentialStore())


@contextmanager
def window(path):
    app = QApplication.instance() or QApplication([])
    ctx = context(path)
    w = MainWindow(ctx)
    try:
        w.settings.vocabulary_auto_enrich = False
        w._request_speech_internal = lambda *a, **kw: None
        w._present_result = lambda *a, **kw: "back"
        v = w.sentence_practice_view
        v.content_preparation_requested.disconnect()
        v.notes.store.set_option("auto_explain", False)
        w.show()
        app.processEvents()
        yield w
    finally:
        w.current_practice_saved = True
        w.close()
        w.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        ctx.database.close()


def row(w, day=ONE):
    w._show_courses()
    w.course_page.reload()
    w.course_page.show_course(COURSE)
    QApplication.processEvents()
    return w.course_page.lesson_rows[day]


def start(w, mode="review"):
    w._start_course_lesson(COURSE, ONE, mode)
    return w.current_course_session.item_stable_keys


def type_sentences(w, n):
    v = w.sentence_practice_view
    for _ in range(n):
        QTest.keyClicks(v.input_edit, v.current_sentence.text)
        QTest.keyClick(v.input_edit, Qt.Key_Return)
        QApplication.processEvents()


def test_restart_partial_first_pass_review_and_toggle(tmp_path):
    with window(tmp_path) as w:
        assert row(w).badge is None
        assert len(start(w, "manual")) == 6
        type_sentences(w, 2)

    with window(tmp_path) as w:
        assert row(w).badge is None
        assert len(start(w, "manual")) == 4
        type_sentences(w, 4)
        b = row(w).badge
        assert b.stats.count == b.stats.measured == 1
        assert b.stats.average == 100
        b.show_details()
        assert b.popup.isVisible()
        assert any(label.text() == "100.0%" for label in b.popup.findChildren(QLabel))
        QTest.mouseClick(b, Qt.LeftButton)
        assert b.stats.mastered and b.popup is None
        assert len(start(w)) == 6
        type_sentences(w, 3)

    with window(tmp_path) as w:
        r = row(w)
        assert r.action.text() == "继续复习"
        assert r.badge.stats.mastered and r.badge.stats.count == 1
        r.action.click()
        assert len(w.current_course_session.item_stable_keys) == 3
        type_sentences(w, 3)
        assert len(start(w)) == 6
        type_sentences(w, 5)
        v = w.sentence_practice_view
        QTest.keyClicks(v.input_edit, v.current_sentence.text)
        v._repeat_current_sentence()
        w._save_sentence_attempt(v.learning.attempts[-1])
        QTest.keyClick(v.input_edit, Qt.Key_Return)
        b = row(w).badge
        assert b.stats.first == b.stats.last
        assert b.stats.measured == b.stats.count == 3 and b.stats.mastered
        b.click()
        assert row(w).badge.stats.count == 3
        assert not w.course_page.lesson_rows[ONE].badge.stats.mastered
        assert w.course_page.lesson_rows[TWO].badge is None
        db = w.context.database.connect()
        assert db.execute("SELECT count(*) FROM learning_events WHERE event_type='course_lesson_completed'").fetchone()[0] == 3
        w.nav_buttons[w.PAGE_STATISTICS].click()
        assert w.study_overview.data.lessons == 3
        assert w.study_overview.data.task_days == 1
        assert w.study_overview.data.checkins == 0


def test_shared_sentences_do_not_grant_another_day_a_pass(tmp_path):
    with window(tmp_path) as w:
        service = w.context.course_learning_service
        progress = w.context.course_progress_service
        review_day = "ai-l1-u01-d05"
        w._start_course_lesson(COURSE, review_day, "manual")
        n = len(w.current_course_session.item_stable_keys)
        type_sentences(w, n)
        w.nav_buttons[w.PAGE_COURSES].click()
        assert w.course_page.lesson_rows[review_day].property("lastStudied")
        assert service.build_session(COURSE, review_day).run.baseline.count == 1
        assert service.build_session(COURSE, ONE).run.baseline.count == 0
        # Completing all the original sentences can satisfy another day's
        # curriculum requirements. No explicit practice happened on that day.
        for day in (ONE, TWO, "ai-l1-u01-d03", "ai-l1-u01-d04"):
            for item in service.build_session(COURSE, day, "review").item_stable_keys:
                progress.complete_item(COURSE, item)
        other = "ai-l1-u01-d07"
        assert progress.get_lesson_states(COURSE)[other] == "completed"
        assert service.build_session(COURSE, other).run.baseline.count == 0


def test_legacy_completion_does_not_multiply_attempts_or_invent_scores(tmp_path):
    ctx = context(tmp_path)
    try:
        progress = ctx.course_progress_service
        service = ctx.course_learning_service
        initial = service.build_session(COURSE, ONE)
        for key in initial.item_stable_keys:
            for _ in range(3):
                progress.start_item(COURSE, key)
                progress.complete_item(COURSE, key)
        run = service.build_session(COURSE, ONE, "review").run
        assert run.baseline.count == 1 and run.baseline.average is None
        assert run.baseline.first and run.baseline.last
        attempt = SimpleNamespace(active_seconds=2, completed=True, started_at=None)
        for correct in (8, 10):
            snapshot = SimpleNamespace(is_complete=True, correct_keystrokes=correct, total_keystrokes=10)
            for key in sorted(run.items):
                def record(db, now):
                    progress.history.record(db, run, key, attempt, snapshot, now)
                progress.complete_item(COURSE, key, record_pass=record)
            run = service.build_session(COURSE, ONE, "review").run
        stats = run.baseline
        assert stats.count == 3 and stats.measured == 2
        assert stats.average == 90 and stats.active_seconds == 24
    finally:
        ctx.database.close()
