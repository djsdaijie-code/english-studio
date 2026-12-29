from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.database.repositories import SettingsRepository
from english_typing_trainer.services.home_learning import HomeLearningService
from english_typing_trainer.services.reading_service import ReadingService
from english_typing_trainer.typing_engine.session import TypingSession
from english_typing_trainer.ui.main_window import MainWindow

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def context(tmp_path):
    app = QApplication.instance() or QApplication([])
    context = build_app_context(data_dir=tmp_path / "data")
    yield context
    app.processEvents()
    context.database.close()


@pytest.fixture
def window(context):
    window = MainWindow(context)
    window.resize(1280, 720)
    window.show()
    QApplication.processEvents()
    yield window
    window.current_practice_saved = True
    window.close()
    window.deleteLater()
    QApplication.processEvents()


def _type(context, article, text):
    material = context.practice_service.load_practice_material(article.id)
    session = TypingSession(material.section_text, speed_mode=material.speed_mode)
    for character in text:
        session.handle_character(character)
    context.practice_service.save_interrupted_session(material, session, session.snapshot())


def test_home_prefers_unfinished_work_and_keeps_reading_separate(context, window):
    reader = window.reading_controller.service
    article = reader.import_article("Reading", "One. Two. Three.")
    _type(context, article, "One.")
    reading = reader.load(article.id)
    reading.index = 1
    reader.save_position(reading)
    with context.database.transaction() as connection:
        connection.execute("UPDATE articles SET last_practiced_at='2025-05-01T10:00:00'")
    window.search_input.setText("unrelated filter")
    window._switch_page(window.PAGE_HOME)
    home = window.home_page
    assert home.continue_card.target.kind == "reading"
    assert home.continue_card.progress.value() == 33
    assert home.continue_card.action_button.text() == "继续学习"
    assert [item.kind for item in home.recent_card.items] == ["typing"]
    assert home.recent_card.items[0].progress == 25
    home.continue_card.action_button.click()
    assert window._reading_is_active()
    assert window.reading_page.material.index == 1
    window.reading_page.move(1)
    window.reading_page.move(1)
    window._switch_page(window.PAGE_HOME)
    assert home.continue_card.target.kind == "typing"
    assert home.recent_card.items[0].progress == 100
    home.recent_card.rows[0][-1].click()
    assert window.reading_page.material.index == 0
    assert not window.reading_page.material.completed
    window._switch_page(window.PAGE_HOME)
    assert home.continue_card.target.kind == "reading"
    assert home.recent_card.items[0].kind == "typing"
    home.recent_card.rows[0][-1].click()
    assert window.current_material.resume_character_index == 4


def test_home_opens_chinese_practice_and_generates_real_error_preview(context, window, monkeypatch):
    article = context.article_library.import_pasted_chinese("古诗", "窗前明月光").article
    _type(context, article, "床前")
    window._switch_page(window.PAGE_HOME)
    home = window.home_page
    assert home.continue_card.progress.value() == 40
    assert context.special_practice_service.recent_error_count() == 1
    assert home.review_count == 0
    from english_typing_trainer.ui.special_practice_page import PracticeGeneratorDialog
    monkeypatch.setattr(PracticeGeneratorDialog, "exec", lambda self: True)
    home.special_card.action_button.click()
    window.special_practice_page._open_generator("error_characters")
    assert window.stack.currentWidget() is window.special_practice_page
    assert window.preview_special_material.practice_type == "error_characters"
    window._switch_page(window.PAGE_HOME)
    home.continue_card.action_button.click()
    assert window.stack.currentWidget() is window.practice_view
    assert window.practice_view.session.start_position == 2
    assert window.current_material.speed_mode == "chinese"


def test_home_opens_recommended_course_and_ignores_paused_courses(context, window):
    target = window.home_page.continue_card.target
    assert target.kind == "course"
    assert target.studied_at is None
    assert window.home_page.course_task.isVisible()
    assert window.home_page.course_card.isVisible()
    assert window.home_page.recent_card.items == []
    window.home_page.continue_card.action_button.click()
    assert window.current_course_session.lesson_id == target.lesson_id
    assert window.current_course_session.session_mode == "recommended"
    window._leave_practice_view()
    context.course_progress_service.set_enrollment_status(target.course_id, "paused")
    window._switch_page(window.PAGE_HOME)
    assert window.home_page.continue_card.target.course_id != target.course_id
    assert window.home_page.recent_card.items == []


def test_home_has_only_one_resume_entry_per_target(context, window):
    course = context.course_repository.list_courses()[0]
    progress = context.course_progress_service
    first = progress.get_next_required_item(course.course_id)
    progress.complete_item(course.course_id, first.stable_key)
    window._switch_page(window.PAGE_HOME)
    home = window.home_page
    active = home.continue_card.target
    assert active.course_id == course.course_id
    assert home.continue_card.action_button.text() == "继续学习"
    assert active not in home.recent_card.items
    assert home.course_task.isVisible()
    assert home.course_target is None
    assert "选课" in home.course_task.action_button.text()
    assert not home.review_task.action_button.isVisible()
    assert not hasattr(home, "error_task")
    reader = window.reading_controller.service
    article = reader.import_article("Second", "Now read this. Then practice.")
    reader.load(article.id)
    with context.database.transaction() as connection:
        connection.execute("UPDATE course_enrollments SET last_studied_at='2025-05-01T10:00:00'")
    window._switch_page(window.PAGE_HOME)
    assert home.continue_card.target.kind == "reading"
    assert home.course_task.isVisible()
    assert home.course_target.course_id == course.course_id
    assert not home.recent_card.items
    home.course_task.action_button.click()
    assert window.current_course_session.lesson_id == active.lesson_id


def test_home_compares_utc_course_and_local_bookmarks_and_ignores_invalid_entries(context):
    reader = ReadingService(context)
    service = HomeLearningService(context, reader)
    article = reader.import_article("Article", "Take notes. Check again.")
    reader.load(article.id)
    course_id = context.course_repository.list_courses()[0].course_id
    course = context.course_progress_service
    now = datetime.now(timezone.utc)
    course._now_provider = lambda: now + timedelta(minutes=1)
    course.enroll(course_id)
    assert service.targets()[0].course_id == course_id
    with context.database.transaction() as connection:
        SettingsRepository(context.database.connect).set_many(
            connection, {reader._key(article.id): '{"index":"broken","total":[]}'}
        )
    assert reader.list_articles()[0][1] == {}
    assert len(service.targets()[2]) == 1
    _type(context, article, "T")
    context.article_library.soft_delete_article(article.id)
    assert all(item.article_id is None for item in service.targets()[2])


def test_home_keeps_older_incomplete_article_even_when_latest_three_are_finished(context):
    service = HomeLearningService(context, ReadingService(context))
    for index in range(4):
        text = f"Text {index}."
        article = context.article_library.import_pasted_english(f"Title {index}", text).article
        _type(context, article, text if index else "T")
    primary, _, recent = service.targets()
    assert primary.title == "Title 0"
    assert len(recent) == 3
    assert all(item.progress == 100 for item in recent)


def test_home_shows_exact_fsrs_cards_without_creating_them(context, window):
    context.vocabulary_learning_service.collect("English", sentence="English is useful.")
    with context.database.transaction() as db:
        db.execute("UPDATE vocabulary_entries SET created_at=date('now','localtime','-1 day')")
    window._switch_page(window.PAGE_HOME)
    assert window.home_page.review_count == 2
    assert context.database.connect().execute("SELECT COUNT(*) FROM vocabulary_review_cards").fetchone()[0] == 0
    window.home_page.review_task.action_button.click()
    assert window.stack.currentWidget() is window.fsrs_review_page
    assert len(window.fsrs_review_page.items) == 2
    window.fsrs_review_page.skip_button.click()
    assert context.learning_time_tracker.active
    window.fsrs_review_page.skip_button.click()
    assert not context.learning_time_tracker.active


def test_course_summary_queries_are_bounded_and_typing_does_not_reload_dashboard(context, window):
    article = context.article_library.import_pasted_english("Test", "A keyboard.").article
    window._begin_practice(context.practice_service.load_practice_material(article.id))
    connection = context.database.connect()
    statements = []
    connection.set_trace_callback(statements.append)
    try:
        course = context.course_repository.list_courses()[0]
        summary = context.course_progress_service.get_course_progress(course.course_id)
        assert summary.total_required_items > 100
        assert len(statements) <= 2
        statements.clear()
        for _ in range(50):
            window._track_learning_activity("typing_activity")
        assert context.learning_time_tracker.active
        assert not statements
    finally:
        connection.set_trace_callback(None)


@pytest.mark.parametrize("mode", ["sentence", "continuous"])
def test_manual_pause_also_pauses_daily_learning(context, window, mode):
    article = context.article_library.import_pasted_english("Test", "First sentence.").article
    window._set_practice_mode(mode)
    window._begin_practice(context.practice_service.load_practice_material(article.id))
    QApplication.processEvents()
    view = window.stack.currentWidget()
    QTest.keyClicks(view.input_edit, "F")
    assert context.learning_time_tracker.active
    view.pause_button.click()
    window._track_learning_activity("audio_finished")
    assert not context.learning_time_tracker.active
    view.pause_button.click()
    QTest.keyClicks(view.input_edit, "i")
    assert context.learning_time_tracker.active
    QApplication.sendEvent(window, QEvent(QEvent.Type.WindowDeactivate))
    assert not context.learning_time_tracker.active


def test_restore_clears_stale_reader_and_waits_for_active_jobs(context, window, monkeypatch):
    backup = context.data_management_service.backup_database()
    article = window.reading_controller.service.import_article("Earlier", "First. Second.")
    window._open_reading_article(article.id)
    window._show_settings()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(backup), ""))
    monkeypatch.setattr(QMessageBox, "warning", lambda *_: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *_: None)
    window._translation_workers.add("pending")
    window._restore_database()
    assert context.article_library.get_article(article.id)
    window._translation_workers.clear()
    window._restore_database()
    assert window.reading_page.material is None
    assert context.article_library.list_articles() == []
    window._switch_page(window.PAGE_HOME)
    assert window.home_page.recent_card.items == []
