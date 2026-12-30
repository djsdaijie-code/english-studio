from __future__ import annotations

import os
from pathlib import Path
import shutil

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.courses.repository import CourseRepository
from english_typing_trainer.services.course_learning import CourseLearningService
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.ui.course_outline import CourseListCard
from english_typing_trainer.ui.course_page import CoursePage
from english_typing_trainer.ui.theme import apply_theme
from english_typing_trainer.ui.main_window import MainWindow
from english_typing_trainer.ui.result_dialog import ResultDialog


PROJECT_ROOT = Path(__file__).resolve().parents[1]
COURSE_ID = "ai-large-models"
DAY_ONE = "ai-l1-u01-d01"
DAY_TWO = "ai-l1-u01-d02"
DAY_SIX = "ai-l1-u01-d06"
CONTEXT_DAY = "ai-l1-u02-d03"
FIRST_ITEM = "ai-large-models-sentence-0001"


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _context(tmp_path: Path, *, courses_root: Path | None = None):
    return build_app_context(
        data_dir=tmp_path / "data",
        credential_store=MemoryCredentialStore(),
        courses_root=courses_root,
    )


def _key(character: str) -> QKeyEvent:
    if character == " ":
        return QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier, " ")
    return QKeyEvent(QKeyEvent.Type.KeyPress, 0, Qt.KeyboardModifier.NoModifier, character)


def test_course_learning_session_adapts_stable_order_without_persistence(tmp_path: Path) -> None:
    context = _context(tmp_path)
    try:
        session = context.course_learning_service.build_session(COURSE_ID, DAY_ONE, "recommended")
        assert session.course_id == COURSE_ID
        assert session.course_stable_key == "ai-large-models-course"
        assert session.unit_id == "ai-l1-u01"
        assert session.lesson_id == DAY_ONE
        assert session.sentence_ids == tuple(f"ai-s{index:04d}" for index in range(1, 7))
        assert session.item_stable_keys[0] == FIRST_ITEM
        assert session.current_item_stable_key == FIRST_ITEM
        assert session.section_text == "".join(item.text for item in session.typing_sentences)
        assert [item.start_offset for item in session.typing_sentences] == sorted(
            item.start_offset for item in session.typing_sentences
        )
        assert all(
            item.id is None and item.article_id is None and item.section_id is None
            for item in session.typing_sentences
        )
        connection = context.database.connect()
        assert connection.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM practice_sessions").fetchone()[0] == 0
    finally:
        context.database.close()


def test_continue_skips_completed_items_and_review_restores_all(tmp_path: Path) -> None:
    context = _context(tmp_path)
    try:
        context.course_progress_service.start_item(COURSE_ID, FIRST_ITEM)
        context.course_progress_service.complete_item(COURSE_ID, FIRST_ITEM)
        continued = context.course_learning_service.build_session(COURSE_ID, DAY_ONE, "manual")
        review = context.course_learning_service.build_session(COURSE_ID, DAY_ONE, "review")
        assert FIRST_ITEM not in continued.item_stable_keys
        assert FIRST_ITEM in review.item_stable_keys
        completed = context.course_progress_service.get_item_progress(COURSE_ID, FIRST_ITEM)
        assert completed.status == "completed"
        assert completed.completed_at is not None
        original_completed_at = completed.completed_at
        context.course_progress_service.start_item(COURSE_ID, FIRST_ITEM)
        context.course_progress_service.complete_item(COURSE_ID, FIRST_ITEM)
        repeated = context.course_progress_service.get_item_progress(COURSE_ID, FIRST_ITEM)
        assert repeated.status == "completed"
        assert repeated.completed_at == original_completed_at
    finally:
        context.database.close()


def test_course_page_lists_hierarchy_progress_and_arbitrary_day(tmp_path: Path) -> None:
    app = _app()
    context = _context(tmp_path)
    page = CoursePage(context.course_repository, context.course_progress_service)
    requested: list[tuple[str, str, str]] = []
    page.lesson_start_requested.connect(lambda course, lesson, mode: requested.append((course, lesson, mode)))
    try:
        page.show()
        app.processEvents()
        assert page.course_list.count() == 3
        assert page.view_stack.currentWidget() is page.browser
        assert page.course_title_label.text() == "AI 与大模型英语"
        assert page.course_count.text() == "3"
        assert "已完成 0 / 56 天" in page.course_meta.text()
        assert page.course_progress.value() == 0
        assert "176 句" in page.course_meta.text()
        card = page.course_list.itemWidget(page.course_list.item(0))
        assert isinstance(card, CourseListCard)
        assert card.property("selected") is True
        assert card.title_label.text() == "AI 与大模型英语"
        assert card.statistics_label.text() == "56 天  ·  未开始"
        assert card.progress_bar.isHidden()
        assert page._progress_activity_type("listening") == "review"
        assert len(page.stages) == 5
        first, second = list(page.stages.values())[:2]
        assert "基础使用" in first.label.text()
        assert first.body.isVisible() and second.body.isHidden()
        assert page.lesson_rows[DAY_ONE].action.text() == "开始学习"
        assert page.lesson_rows[DAY_TWO].action.text() == "开始"
        assert len(page.lesson_rows) == 56
        assert len({unit for _, unit, _, _ in page._lesson_index.values()}) == 8
        first.header.click()
        assert not first.body.isVisible()
        assert page.locate_button.isVisibleTo(page)
        page.locate_button.click()
        app.processEvents()
        assert first.body.isVisible()
        QTest.mouseClick(page.lesson_rows[DAY_TWO], Qt.MouseButton.LeftButton)
        assert page.view_stack.currentWidget() is page.lesson_view
        assert page.back_to_course_button.text().startswith("←")
        assert page.back_to_course_button.objectName() == "CourseBackButton"
        assert "第 2 天" in page.lesson_title_label.text()
        assert "前面的课程尚未全部完成" in page.lesson_warning_label.text()
        assert page.capability_buttons["tts"].isVisibleTo(page)
        assert set(page.capability_buttons) == {"tts"}
        assert "查看与收藏单词" not in {b.text() for b in page.lesson_view.findChildren(QPushButton)}
        page.start_lesson_button.click()
        assert requested == [(COURSE_ID, DAY_TWO, "manual")]
    finally:
        page.close()
        context.database.close()


def test_course_page_progress_and_completed_day_switch_to_review(tmp_path: Path) -> None:
    _app()
    context = _context(tmp_path)
    page = CoursePage(context.course_repository, context.course_progress_service)
    try:
        lesson = context.course_repository.get_lesson(COURSE_ID, DAY_ONE)
        assert lesson is not None
        for sentence_id in lesson.new_sentence_ids:
            sentence = context.course_repository.get_sentence(COURSE_ID, sentence_id)
            assert sentence is not None
            context.course_progress_service.complete_item(COURSE_ID, sentence.stable_key)
        page.reload()
        requested = []
        page.lesson_start_requested.connect(lambda *args: requested.append(args))
        card = page.course_list.itemWidget(page.course_list.item(0))
        assert card.progress_bar.value() == 3
        assert "已完成 3%" in card.statistics_label.text()
        assert page.lesson_rows[DAY_ONE].action.text() == "复习"
        assert page.lesson_rows[DAY_TWO].action.text() == "继续学习"
        assert [key for key, row in page.lesson_rows.items() if row.property("current")] == [DAY_TWO]
        page.lesson_rows[DAY_ONE].action.click()
        page.lesson_rows[DAY_TWO].action.click()
        assert requested == [(COURSE_ID, DAY_ONE, "review"), (COURSE_ID, DAY_TWO, "recommended")]
        page.show_lesson(COURSE_ID, DAY_ONE)
        assert "6/6" in page.lesson_progress_label.text()
        assert page.start_lesson_button.text() == "重新复习"
        assert page.start_lesson_button.property("sessionMode") == "review"
        next_lesson = context.course_progress_service.get_next_lesson(COURSE_ID)
        assert next_lesson is not None and next_lesson.lesson_id == DAY_TWO
    finally:
        page.close()
        context.database.close()


def test_main_window_course_typing_updates_state_without_article_writes(tmp_path: Path) -> None:
    app = _app()
    context = _context(tmp_path)
    window = MainWindow(context)
    try:
        window.show()
        window._start_course_lesson(COURSE_ID, DAY_ONE, "manual")
        app.processEvents()
        assert window.stack.currentWidget() is window.sentence_practice_view
        assert window.current_course_session is not None
        first = window.sentence_practice_view.current_sentence
        assert first is not None
        for character in first.text:
            window.sentence_practice_view._handle_key(_key(character))
        app.processEvents()
        state = context.course_progress_service.get_item_progress(COURSE_ID, FIRST_ITEM)
        assert state.status == "completed"
        assert window.sentence_practice_view.translation_status.text() == "课程译文"
        assert "句型：Start + noun." in window.sentence_practice_view.expressions_label.text()
        assert "核心词：start · chat" in window.sentence_practice_view.expressions_label.text()
        assert "未接入课程词汇能力" not in window.sentence_practice_view.expressions_label.text()
        assert window.sentence_practice_view.text_browser._word_collection_enabled
        assert hasattr(window.sentence_practice_view, "speech_controls")
        view = window.sentence_practice_view
        assert "查看单词" not in {b.text() for b in view.findChildren(QPushButton)}
        assert view.review.buttons
        assert all(play.isVisibleTo(view) and star.isVisibleTo(view)
                   for play, star in view.review.buttons.values())
        connection = context.database.connect()
        assert connection.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM sentence_attempts").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM practice_sessions").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM tts_audio_cache").fetchone()[0] == 0
    finally:
        window.current_practice_saved = True
        window.current_course_session = None
        window.close()
        context.database.close()


def test_course_sentence_context_menu_collection_updates_vocabulary_in_place(
    tmp_path: Path,
) -> None:
    app = _app()
    context = _context(tmp_path)
    window = MainWindow(context)
    try:
        context.course_progress_service.complete_item(
            COURSE_ID, "ai-large-models-sentence-0034"
        )
        window.show()
        window._start_course_lesson(COURSE_ID, CONTEXT_DAY, "manual")
        app.processEvents()
        assert window.current_course_session is not None
        assert (
            window.current_course_session.current_item_stable_key
            == "ai-large-models-sentence-0035"
        )

        window._collect_selected_word("context", 7, 14)
        app.processEvents()

        entry = context.vocabulary_learning_service.repository.get_by_word("context")
        assert entry is not None
        assert window.vocabulary_quick_access.word_label.text() == "context"
        assert window.vocabulary_quick_access.added_popup.isVisibleTo(window)
        assert window.sentence_practice_view.input_edit.hasFocus()
    finally:
        window.current_practice_saved = True
        window.current_course_session = None
        window.close()
        context.database.close()


def test_course_typing_prefetches_and_auto_reads_audio(tmp_path: Path) -> None:
    app = _app()
    context = _context(tmp_path)
    window = MainWindow(context)
    try:
        window.show()
        window._start_course_lesson(COURSE_ID, DAY_ONE, "manual")
        app.processEvents()
        view = window.sentence_practice_view
        first = view.current_sentence
        assert first is not None
        prepared = []
        requested = []
        view.content_preparation_requested.disconnect(window._prepare_sentence_content)
        view.content_preparation_requested.connect(lambda sentence, speed: prepared.append((sentence, speed)))
        view.speech_requested.disconnect(window._request_speech)
        view.speech_requested.connect(lambda text, speed, controls: requested.append((text, speed, controls)))

        view._handle_key(_key(first.text[0]))
        app.processEvents()
        assert prepared and prepared[0][0] == first

        for character in first.text[1:]:
            view._handle_key(_key(character))
        app.processEvents()

        assert view.translation_status.text() == "课程译文"
        assert hasattr(view, "speech_controls")
        assert requested and requested[-1][0] == first.normalized_text
    finally:
        window.current_practice_saved = True
        window.current_course_session = None
        window.close()
        context.database.close()


def test_course_reinforcement_day_completes_independent_review_progress(
    tmp_path: Path,
) -> None:
    app = _app()
    context = _context(tmp_path)
    window = MainWindow(context)
    try:
        window.show()
        window._start_course_lesson(COURSE_ID, DAY_SIX, "manual")
        app.processEvents()
        session = window.current_course_session
        sentence = window.sentence_practice_view.current_sentence
        assert session is not None and sentence is not None
        assert "reinforcement" in session.activity_types_by_item[0]
        stable_key = session.item_stable_keys[0]

        for character in sentence.text:
            window.sentence_practice_view._handle_key(_key(character))
        app.processEvents()

        assert context.course_progress_service.get_activity_progress(
            COURSE_ID, stable_key, "review"
        ).status == "completed"
    finally:
        window.current_practice_saved = True
        window.current_course_session = None
        window.close()
        context.database.close()


def test_course_capability_ui_exposes_ai_read_aloud_without_follow_reading(
    tmp_path: Path,
) -> None:
    app = _app()
    context = _context(tmp_path)
    window = MainWindow(context)
    try:
        window.show()
        assert not hasattr(window, "dictation_page")
        assert not hasattr(window, "pronunciation_page")
        requested = []
        window._request_course_speech = lambda *args, **kwargs: requested.append((args, kwargs))
        window._show_courses()
        window.course_page.show_lesson(COURSE_ID, DAY_TWO)
        window.course_page.capability_buttons["tts"].click()
        app.processEvents()
        assert requested
        assert requested[0][0][0] == "Save this useful response."

        connection = context.database.connect()
        assert connection.execute("SELECT COUNT(*) FROM course_capability_attempts").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 0
    finally:
        window.current_practice_saved = True
        window.current_course_session = None
        window.close()
        context.database.close()


def test_course_exit_preserves_in_progress_and_reopens_at_unfinished_item(tmp_path: Path) -> None:
    app = _app()
    context = _context(tmp_path)
    window = MainWindow(context)
    try:
        window.show()
        window._start_course_lesson(COURSE_ID, DAY_ONE, "manual")
        first = window.sentence_practice_view.current_sentence
        assert first is not None
        window.sentence_practice_view._handle_key(_key(first.text[0]))
        app.processEvents()
        assert context.course_progress_service.get_item_progress(COURSE_ID, FIRST_ITEM).status == "in_progress"
        window._leave_practice_view()
        assert window.stack.currentWidget() is window.course_page
        assert window.nav_buttons[window.PAGE_COURSES].property("active") == "true"
        assert "学习中" in window.course_page.lesson_progress_label.text()
        window._start_course_lesson(COURSE_ID, DAY_ONE, "manual")
        assert window.current_course_session is not None
        assert window.current_course_session.current_item_stable_key == FIRST_ITEM
    finally:
        window.current_practice_saved = True
        window.current_course_session = None
        window.close()
        context.database.close()


def test_course_result_next_action_opens_recommended_day_without_practice_row(
    tmp_path: Path,
    monkeypatch,
) -> None:
    _app()
    context = _context(tmp_path)
    window = MainWindow(context)
    try:
        lesson = context.course_repository.get_lesson(COURSE_ID, DAY_ONE)
        assert lesson is not None
        for sentence_id in lesson.new_sentence_ids:
            sentence = context.course_repository.get_sentence(COURSE_ID, sentence_id)
            assert sentence is not None
            context.course_progress_service.complete_item(COURSE_ID, sentence.stable_key)
        window._start_course_lesson(COURSE_ID, DAY_ONE, "review")

        def choose_next(dialog: ResultDialog) -> int:
            dialog.action = "next"
            return 0

        monkeypatch.setattr(ResultDialog, "exec", choose_next)
        window._handle_course_session_completed(window.sentence_practice_view.current_snapshot())
        assert window.current_course_session is not None
        assert window.current_course_session.lesson_id == DAY_TWO
        assert context.database.connect().execute(
            "SELECT COUNT(*) FROM practice_sessions"
        ).fetchone()[0] == 0
    finally:
        window.current_practice_saved = True
        window.current_course_session = None
        window.close()
        context.database.close()


def test_broken_course_is_isolated_and_missing_catalog_is_a_page_error(tmp_path: Path) -> None:
    app = _app()
    copied = tmp_path / "broken-courses"
    shutil.copytree(PROJECT_ROOT / "courses", copied)
    (copied / "ai-large-models" / "course.json").write_text("{", encoding="utf-8")
    broken_context = _context(tmp_path / "broken", courses_root=copied)
    broken_page = CoursePage(
        broken_context.course_repository,
        broken_context.course_progress_service,
    )
    missing_context = _context(tmp_path / "missing", courses_root=tmp_path / "no-courses")
    missing_page = CoursePage(
        missing_context.course_repository,
        missing_context.course_progress_service,
    )
    try:
        app.processEvents()
        assert broken_page.course_list.count() == 2
        assert broken_page.course_list.item(0).data(Qt.ItemDataRole.UserRole) == "global-car-logos"
        assert broken_page.failure_label.isVisibleTo(broken_page) or broken_page.failure_label.text()
        assert "部分课程加载失败" in broken_page.failure_label.text()
        assert missing_page.course_list.count() == 0
        assert "课程目录暂时无法读取" in missing_page.catalog_error_label.text()
        assert missing_page.reload_button.isEnabled()
        missing_page.show_lesson(COURSE_ID, DAY_ONE)
        assert "课程目录暂时无法读取" in missing_page.catalog_error_label.text()
    finally:
        broken_page.close()
        missing_page.close()
        broken_context.database.close()
        missing_context.database.close()


def test_paused_course_has_no_automatic_next_but_day_remains_browsable(tmp_path: Path) -> None:
    _app()
    context = _context(tmp_path)
    page = CoursePage(context.course_repository, context.course_progress_service)
    try:
        context.course_progress_service.enroll(COURSE_ID)
        context.course_progress_service.set_enrollment_status(COURSE_ID, "paused")
        page.reload()
        page.show_course(COURSE_ID)
        assert not any(row.property("current") for row in page.lesson_rows.values())
        assert page.locate_button.isHidden()
        assert page.lesson_rows[DAY_TWO].action.text() == "开始"
        assert "不提供自动下一课" in page.recommended_label.text()
        page.show_lesson(COURSE_ID, DAY_TWO)
        assert page.start_lesson_button.isEnabled()
    finally:
        page.close()
        context.database.close()


def test_recent_course_and_last_practiced_lesson_survive_reopen(tmp_path):
    app = _app()
    ctx = _context(tmp_path)
    course = ctx.course_repository.get_course("global-car-logos")
    unit = course.levels[-1].units[-1]
    item = unit.sentences[-1]
    ctx.course_progress_service.start_item(course.course_id, item.stable_key)
    ctx.database.close()
    w = MainWindow(ctx)
    try:
        w.show()
        w.course_page.search.setText("AI")
        w.home_page.course_card.action_button.click()
        app.processEvents()
        page = w.course_page
        assert page.course_list.currentRow() == 0
        assert page.current_course_id == course.course_id
        row = page.lesson_rows[item.lesson_id]
        assert row.property("lastStudied") and row.isVisibleTo(page)
        assert page.outline.viewport().rect().intersects(row.geometry().translated(
            row.parentWidget().mapTo(page.outline.viewport(), row.rect().topLeft())))
        assert not page.search.text()
        assert w.nav_buttons[w.PAGE_LEARNING_CONTENT].text() == "自主学习"
        w.nav_buttons[w.PAGE_LEARNING_CONTENT].click()
        assert w.learning_content_page.content_stack.count() == 3
    finally:
        w.close()
        ctx.database.close()


def test_course_index_filters_and_handles_empty_matches_without_writes(tmp_path: Path) -> None:
    app = _app()
    context = _context(tmp_path)
    page = CoursePage(context.course_repository, context.course_progress_service)
    try:
        page.resize(1100, 720)
        page.show()
        app.processEvents()
        view = page.course_list
        position = view.visualItemRect(view.item(1)).center()
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=position)
        assert page.current_course_id == "global-car-logos"
        cars = context.course_repository.get_course("global-car-logos")
        assert cars is not None
        assert list(page.stages) == [level.level_id for level in cars.levels]
        assert page.course_title_label.text() == "全球汽车品牌与车标英语"
        assert list(page.lesson_rows) == list(cars.lesson_days)
        page.stages[cars.levels[-1].level_id].header.setChecked(True)
        assert page.lesson_rows[next(reversed(cars.lesson_days))].isVisibleTo(page)
        page.search.setText("defi")
        assert page.course_count.text() == "1"
        assert page.current_course_id == "crypto-blockchain-english"
        crypto = context.course_repository.get_course(page.current_course_id)
        assert crypto is not None
        assert list(page.stages) == [level.level_id for level in crypto.levels]
        assert page.stages[crypto.levels[0].level_id].body.isVisibleTo(page)
        page.search.setText("没有这门课程")
        assert page.empty_label.isVisibleTo(page)
        assert not page.lesson_rows and not page.current_course_id
        page.search.setText("AI")
        assert page.current_course_id == COURSE_ID
        page.search.clear()
        assert page.course_count.text() == "3"
        page.search.setText("汽车")
        page.show_lesson(COURSE_ID, DAY_TWO)
        page.back_to_course_button.click()
        assert page.course_title_label.text() == "AI 与大模型英语"
        assert page.search.text() == ""
        assert context.course_progress_service.get_enrollment(COURSE_ID) is None
    finally:
        page.close()
        context.database.close()


def test_course_browser_switches_units_and_returns_to_the_right_day(tmp_path: Path) -> None:
    app = _app()
    context = _context(tmp_path)
    page = CoursePage(context.course_repository, context.course_progress_service)
    try:
        page.show()
        panel = list(page.stages.values())[1]
        panel.header.click()
        app.processEvents()
        assert panel.body.isVisibleTo(page)
        page.lesson_rows["ai-l2-u04-d01"].click()
        assert "跳学" in page.lesson_warning_label.text()
        page.back_to_course_button.click()
        app.processEvents()
        assert list(page.stages.values())[1].body.isVisibleTo(page)
        assert page.lesson_rows["ai-l2-u04-d01"].isVisibleTo(page)
        assert page.locate_button.isVisibleTo(page)
        page.locate_button.click()
        assert list(page.stages.values())[0].body.isVisibleTo(page)
        assert page.lesson_rows[DAY_ONE].isVisibleTo(page)
        assert context.course_progress_service.get_enrollment(COURSE_ID) is None
    finally:
        page.close()
        context.database.close()


def test_course_panel_layout_at_minimum_window_and_theme_change(tmp_path: Path) -> None:
    app = _app()
    context = _context(tmp_path)
    window = MainWindow(context)
    page = window.course_page
    try:
        window._show_courses()
        window.show()
        for width, height, theme in ((1500, 1000, "light"), (1280, 720, "dark")):
            window.resize(width, height)
            apply_theme(window, theme)
            for index in [1, 2, 0]:
                page.course_list.setCurrentRow(index)
                app.processEvents()
                app.processEvents()
                card = page.course_list.itemWidget(page.course_list.item(index))
                assert page.course_list.viewport().rect().contains(card.geometry())
                visible = [row for row in page.lesson_rows.values() if row.isVisibleTo(page)]
                assert len(visible) == sum(len(u.lessons) for u in context.course_repository.list_courses()[index].levels[0].units)
                assert min(row.height() for row in visible) >= 40
                assert page.outline.horizontalScrollBar().maximum() == 0
                assert not window.vocabulary_quick_access.book_button.isVisible()
                assert page.outline.viewport().rect().contains(visible[0].mapTo(page.outline.viewport(), visible[0].rect().center()))
                assert visible[0].action.isVisibleTo(page)
                assert visible[0].action.height() <= visible[0].height()
    finally:
        window.close()
        context.database.close()


def test_lesson_statuses_batch_reads_and_switching_stages_does_not_query(tmp_path: Path) -> None:
    _app()
    context = _context(tmp_path)
    page = CoursePage(context.course_repository, context.course_progress_service)
    db = context.database.connect()
    try:
        context.course_progress_service.start_item(COURSE_ID, FIRST_ITEM)
        sql = []
        db.set_trace_callback(sql.append)
        states = context.course_progress_service.get_lesson_states(COURSE_ID)
        assert len(states) == 56 and states[DAY_ONE] == "in_progress"
        assert len([q for q in sql if q.strip().upper().startswith("SELECT")]) == 2
        sql.clear()
        for panel in page.stages.values():
            panel.header.click()
        page.lesson_search.setText("Day 42")
        page.locate_button.click()
        assert not sql
    finally:
        db.set_trace_callback(None)
        page.close()
        context.database.close()


def test_outline_search_across_units_filters_and_start_without_writes(tmp_path: Path) -> None:
    app = _app()
    context = _context(tmp_path)
    page = CoursePage(context.course_repository, context.course_progress_service)
    page.resize(1000, 590)
    page.show()
    app.processEvents()
    course = context.course_repository.get_course(COURSE_ID)
    requested = []
    page.lesson_start_requested.connect(lambda *args: requested.append(args))
    try:
        last = course.levels[-1].units[-1].lessons[-1]
        row = page.lesson_rows[last.lesson_id]
        assert last.day == 7 and "第 56 天" in row.accessibleName()
        for query in ("Day 56", "第 56 天", "56", last.title):
            page.lesson_search.setText(query)
            app.processEvents()
            assert row.isVisibleTo(page) and not page.lesson_rows[DAY_ONE].isVisibleTo(page)
        page.lesson_search.setText("56")
        page.outline_filter.setCurrentIndex(2)
        assert page.no_match.isVisibleTo(page)
        page.outline_filter.setCurrentIndex(1)
        assert not page.no_match.isVisibleTo(page)
        row.action.click()
        assert requested == [(COURSE_ID, last.lesson_id, "manual")]
        row.click()
        assert "第 56 天" in page.lesson_title_label.text()
        page.back_to_course_button.click()
        QTest.qWait(20)
        viewport = page.outline.viewport()
        button = page.lesson_rows[last.lesson_id].action
        assert viewport.rect().contains(button.mapTo(viewport, button.rect().center()))
        page.lesson_search.setText("不存在的关键词")
        page.outline_filter.setCurrentIndex(2)
        page.locate_button.click()
        QTest.qWait(20)
        assert not page.lesson_search.text() and page.outline_filter.currentIndex() == 0
        first = page.lesson_rows[DAY_ONE].action
        assert viewport.rect().contains(first.mapTo(viewport, first.rect().center()))
        assert context.course_progress_service.get_enrollment(COURSE_ID) is None
    finally:
        page.close()
        context.database.close()
