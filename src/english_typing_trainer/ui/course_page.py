from __future__ import annotations

import logging
import re
from functools import partial

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListView, QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton, QScrollArea,
    QStackedLayout, QStackedWidget, QVBoxLayout, QWidget,
)

from english_typing_trainer.ui.controls import ChoiceBox
from english_typing_trainer.courses.models import Course, CourseLesson, CourseSentence, CourseUnit
from english_typing_trainer.courses.repository import CourseRepository
from english_typing_trainer.services.course_learning import lesson_typing_paragraph
from english_typing_trainer.services.course_progress import CourseProgressService
from english_typing_trainer.ui.course_outline import CourseListCard, LessonRow, StagePanel
from english_typing_trainer.ui.navigation_icons import navigation_icon
from english_typing_trainer.ui.lesson_badge import LessonBadge


_ITEM_STATUS_TEXT = {
    "not_started": "未开始",
    "in_progress": "学习中",
    "completed": "已完成",
    "skipped": "暂时跳过",
    "failed": "失败，可重试",
}
_ENROLLMENT_STATUS_TEXT = {
    "active": "学习中",
    "paused": "已暂停",
    "completed": "已完成",
    "archived": "已归档",
}
_ACTIVITY_TYPE_TEXT = {
    "typing": "打字",
    "listening": "朗读",
    "vocabulary": "词汇",
    "fsrs": "课程复习",
    "review": "课程复习",
    "reinforcement": "重点巩固",
}


class CoursePage(QWidget):
    """Course list, hierarchy and lesson confirmation in one navigable page."""

    lesson_start_requested = Signal(str, str, str)
    paragraph_requested = Signal(str, str)
    capability_requested = Signal(str, str, str)

    def __init__(
        self,
        courses: CourseRepository,
        progress: CourseProgressService,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.courses = courses
        self.progress = progress
        self._logger = logging.getLogger(__name__)
        self.current_course_id: str | None = None
        self.current_lesson_id: str | None = None
        self._courses: dict[str, Course] = {}
        self._percentages: dict[str, int | None] = {}
        self._recommended: CourseLesson | None = None
        self.lesson_rows: dict[str, LessonRow] = {}
        self.stages: dict[str, StagePanel] = {}
        self._lesson_index: dict[str, tuple[str, str, int, str]] = {}
        self._unit_labels: dict[str, QLabel] = {}
        self._expanded: set[str] = set()
        self._build_ui()
        self.reload()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.view_stack = QStackedWidget()
        root.addWidget(self.view_stack)
        self.browser = QWidget()
        self.view_stack.addWidget(self.browser)
        self.lesson_view = self._build_lesson_view()
        self.view_stack.addWidget(self.lesson_view)
        layout = QVBoxLayout(self.browser)
        layout.setContentsMargins(16, 16, 16, 14)
        layout.setSpacing(10)
        self.catalog_error_label = QLabel()
        self.failure_label = QLabel()
        for banner in (self.catalog_error_label, self.failure_label):
            banner.setTextFormat(Qt.TextFormat.PlainText)
            banner.setWordWrap(True)
            banner.setProperty("role", "course-warning")
            layout.addWidget(banner)
        panels = QHBoxLayout()
        panels.setSpacing(12)
        layout.addLayout(panels, 1)
        index = QFrame()
        index.setObjectName("CoursePanel")
        index.setMinimumWidth(292)
        index.setMaximumWidth(380)
        panels.addWidget(index, 30)
        left = QVBoxLayout(index)
        left.setContentsMargins(10, 12, 10, 8)
        left.setSpacing(9)
        heading = QHBoxLayout()
        heading.setContentsMargins(5, 0, 5, 0)
        title = QLabel("我的课程")
        title.setProperty("role", "course-index-title")
        self.course_count = QLabel()
        self.course_count.setObjectName("CourseCount")
        self.course_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.reload_button = QPushButton()
        self.reload_button.setObjectName("CourseReload")
        self.reload_button.setIcon(navigation_icon("refresh", "#728c69"))
        self.reload_button.setToolTip("重新加载课程")
        self.reload_button.setAccessibleName("重新加载课程")
        self.reload_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reload_button.clicked.connect(lambda: self.reload(force=True))
        heading.addWidget(title)
        heading.addWidget(self.course_count)
        heading.addStretch(1)
        heading.addWidget(self.reload_button)
        left.addLayout(heading)
        self.search = QLineEdit()
        self.search.setObjectName("CourseSearch")
        self.search.setPlaceholderText("搜索课程")
        self.search.setAccessibleName("搜索课程")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(navigation_icon("search", "#728c69"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self._filter_courses)
        left.addWidget(self.search)
        self.course_list = QListWidget()
        self.course_list.setObjectName("CourseList")
        self.course_list.setAccessibleName("我的课程")
        self.course_list.setResizeMode(QListView.ResizeMode.Adjust)
        self.course_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.course_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.course_list.setSpacing(4)
        self.course_list.currentItemChanged.connect(self._selection_changed)
        left.addWidget(self.course_list, 1)
        self.search.returnPressed.connect(self.course_list.setFocus)

        right = QFrame()
        right.setObjectName("CoursePanel")
        panels.addWidget(right, 73)
        self.detail_stack = QStackedLayout(right)
        self.empty_label = QLabel()
        self.empty_label.setProperty("role", "subtitle")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail_stack.addWidget(self.empty_label)
        self.detail_view = QWidget()
        self.detail_view.setObjectName("CourseDetail")
        self.detail_stack.addWidget(self.detail_view)
        detail = QVBoxLayout(self.detail_view)
        detail.setContentsMargins(18, 13, 18, 12)
        detail.setSpacing(8)
        top = QHBoxLayout()
        self.course_title_label = QLabel()
        self.course_title_label.setTextFormat(Qt.TextFormat.PlainText)
        self.course_title_label.setProperty("role", "course-heading")
        self.course_title_label.setWordWrap(True)
        top.addWidget(self.course_title_label, 1)
        self.info_button = QPushButton("课程介绍")
        self.info_button.setObjectName("CourseLink")
        self.info_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.info_button.clicked.connect(self._show_info)
        top.addWidget(self.info_button)
        detail.addLayout(top)
        self.course_meta = QLabel()
        self.course_meta.setProperty("role", "course-meta")
        detail.addWidget(self.course_meta)
        progress = QHBoxLayout()
        self.course_progress = QProgressBar()
        self.course_progress.setObjectName("StudyProgress")
        self.course_progress.setTextVisible(False)
        self.course_progress.setFixedHeight(9)
        self.course_percent = QLabel()
        progress.addWidget(self.course_progress, 1)
        progress.addWidget(self.course_percent)
        detail.addLayout(progress)
        controls = QHBoxLayout()
        self.outline_filter = ChoiceBox()
        self.outline_filter.setAccessibleName("课时状态")
        self.outline_filter.addItems(["全部目录", "未完成", "已完成"])
        self.outline_filter.currentIndexChanged.connect(self._filter_outline)
        controls.addWidget(self.outline_filter)
        controls.addStretch(1)
        self.lesson_search = QLineEdit()
        self.lesson_search.setObjectName("CourseSearch")
        self.lesson_search.setPlaceholderText("搜索课时")
        self.lesson_search.setAccessibleName("搜索课时")
        self.lesson_search.setMaxLength(100)
        self.lesson_search.setMaximumWidth(230)
        self.lesson_search.setClearButtonEnabled(True)
        self.lesson_search.addAction(navigation_icon("search", "#728c69"), QLineEdit.LeadingPosition)
        self.lesson_search.textChanged.connect(self._filter_outline)
        controls.addWidget(self.lesson_search, 1)
        self.locate_button = QPushButton("定位当前课")
        self.locate_button.setProperty("variant", "home-outline")
        self.locate_button.setIcon(navigation_icon("practice"))
        self.locate_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.locate_button.clicked.connect(self._locate_current)
        controls.addWidget(self.locate_button)
        detail.addLayout(controls)
        self.recommended_label = QLabel()
        self.recommended_label.setWordWrap(True)
        self.recommended_label.setProperty("role", "course-meta")
        detail.addWidget(self.recommended_label)
        notice = QHBoxLayout()
        self.version_notice_label = QLabel()
        self.version_notice_label.setWordWrap(True)
        self.version_notice_label.setProperty("role", "course-warning")
        self.view_new_content_button = QPushButton("查看新内容")
        self.view_new_content_button.clicked.connect(self._locate_current)
        notice.addWidget(self.version_notice_label, 1)
        notice.addWidget(self.view_new_content_button)
        detail.addLayout(notice)
        self.outline = QScrollArea()
        self.outline.setObjectName("CourseOutline")
        self.outline.setWidgetResizable(True)
        self.outline.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        detail.addWidget(self.outline, 1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._size_rows()

    def _size_rows(self) -> None:
        height = min(56, max(40, (self.height() - 320) // 7))
        for row in self.lesson_rows.values():
            row.setFixedHeight(height)
        for panel in self.stages.values():
            panel.header.setFixedHeight(max(42, height))

    def _build_lesson_view(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(32, 18, 32, 24)
        layout.setSpacing(12)
        top = QHBoxLayout()
        self.back_to_course_button = QPushButton("←  返回课程目录")
        self.back_to_course_button.setObjectName("CourseBackButton")
        self.back_to_course_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_to_course_button.clicked.connect(self._return_to_current_course)
        self.start_lesson_button = QPushButton("开始学习")
        self.start_lesson_button.setProperty("variant", "primary")
        self.start_lesson_button.clicked.connect(self._emit_current_lesson)
        top.addWidget(self.back_to_course_button)
        top.addStretch(1)
        self.write_button = QPushButton("看中写英")
        self.write_button.clicked.connect(lambda: self.lesson_start_requested.emit(
            self.current_course_id, self.current_lesson_id, "writing"))
        top.addWidget(self.write_button)
        top.addWidget(self.start_lesson_button)
        layout.addLayout(top)

        self.capability_row = QWidget()
        capability_layout = QHBoxLayout(self.capability_row)
        capability_layout.setContentsMargins(0, 0, 0, 0)
        read_aloud = QPushButton("朗读")
        read_aloud.clicked.connect(lambda: self._emit_capability("tts"))
        capability_layout.addWidget(read_aloud)
        self.capability_buttons = {"tts": read_aloud}
        self.paragraph_button = QPushButton("整段跟打")
        self.paragraph_button.clicked.connect(self._emit_paragraph)
        capability_layout.addWidget(self.paragraph_button)
        capability_layout.addStretch(1)
        layout.addWidget(self.capability_row)

        self.lesson_title_label = QLabel("")
        self.lesson_title_label.setProperty("role", "section-title")
        self.lesson_description_label = QLabel("")
        self.lesson_description_label.setWordWrap(True)
        self.lesson_goals_label = QLabel("")
        self.lesson_goals_label.setWordWrap(True)
        self.lesson_counts_label = QLabel("")
        self.lesson_progress_label = QLabel("")
        self.lesson_warning_label = QLabel("")
        self.lesson_warning_label.setWordWrap(True)
        self.lesson_warning_label.setStyleSheet("color:#b54708;")
        for widget in (
            self.lesson_title_label,
            self.lesson_description_label,
            self.lesson_goals_label,
            self.lesson_counts_label,
            self.lesson_progress_label,
            self.lesson_warning_label,
        ):
            layout.addWidget(widget)
        self.lesson_items = QListWidget()
        layout.addWidget(self.lesson_items, stretch=1)
        self.lesson_error_label = QLabel("")
        self.lesson_error_label.setWordWrap(True)
        self.lesson_error_label.setStyleSheet("color:#b42318;")
        layout.addWidget(self.lesson_error_label)
        return page

    def reload(self, *, force: bool = False, resume: bool = False) -> None:
        selected = self.current_course_id
        if resume:
            self.current_lesson_id = None
            with QSignalBlocker(self.search):
                self.search.clear()
        self.view_stack.setCurrentWidget(self.browser)
        self.catalog_error_label.hide()
        self.failure_label.hide()
        self._courses.clear()
        self._percentages.clear()
        with QSignalBlocker(self.course_list):
            self.course_list.clear()
        try:
            catalog = self.courses.reload() if force else self.courses.load_catalog()
        except Exception as exc:
            self._log_course_read_error("catalog", exc)
            self._show_list_error(f"课程目录暂时无法读取：{exc}\n请检查课程资源后重新加载。")
            self._filter_courses()
            return

        if catalog.failures:
            summaries = [
                f"{failure.course_id or '未知课程'}：{failure.reason}"
                for failure in catalog.failures
            ]
            self.failure_label.setText("部分课程加载失败，其他课程仍可使用：\n" + "\n".join(summaries))
            self.failure_label.show()

        recent: tuple[float, str] | None = None
        cards = []
        for course in catalog.courses:
            self._courses[course.course_id] = course
            try:
                enrollment = self.progress.get_enrollment(course.course_id)
                summary = self.progress.get_course_progress(course.course_id)
                status = _ENROLLMENT_STATUS_TEXT[enrollment.status] if enrollment else "未开始"
                percentage = round(summary.completion_percentage)
                if not summary.is_completed:
                    percentage = min(percentage, 99)
                    if status == "已完成":
                        status = "有新内容"
                if enrollment and enrollment.status in {"active", "completed"} and enrollment.last_studied_at:
                    candidate = (enrollment.last_studied_at.timestamp(), course.course_id)
                    if recent is None or candidate > recent:
                        recent = candidate
            except Exception as exc:
                self._log_progress_error(course, None, exc)
                status, percentage = "状态不可用", None
            self._percentages[course.course_id] = percentage
            cards.append((course, status, percentage))
        if recent:
            cards.sort(key=lambda data: data[0].course_id != recent[1])
        for course, status, percentage in cards:
            card = CourseListCard(course, status, percentage)
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, course.course_id)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{course.title}，{card.statistics_label.text()}")
            item.setToolTip(course.subtitle or course.title)
            item.setSizeHint(QSize(0, 80 if not card.progress_bar.isHidden() else 70))
            self.course_list.addItem(item)
            self.course_list.setItemWidget(item, card)
        if recent and (resume or selected not in self._courses):
            selected = recent[1]
        self._filter_courses(preferred=selected, refresh=True)

    def _filter_courses(
        self, _text: str = "", *, preferred: str | None = None, refresh: bool = False,
    ) -> None:
        query = self.search.text().strip().casefold()
        preferred = preferred or self.current_course_id
        selected = None
        count = 0
        with QSignalBlocker(self.course_list):
            for i in range(self.course_list.count()):
                item = self.course_list.item(i)
                course = self._courses[item.data(Qt.ItemDataRole.UserRole)]
                match = query in " ".join((course.title, course.subtitle, *course.topics)).casefold()
                item.setHidden(not match)
                if match:
                    count += 1
                    if selected is None or course.course_id == preferred:
                        selected = item
            self.course_list.setCurrentItem(selected)
        self.course_count.setText(str(count))
        if selected is None:
            self.current_course_id = self.current_lesson_id = None
            self._clear_outline()
            self.empty_label.setText(
                "没有找到匹配的课程，试试其他关键词。" if self._courses
                else "当前没有可用课程，请重新加载。"
            )
            self.detail_stack.setCurrentWidget(self.empty_label)
        elif refresh or selected.data(Qt.ItemDataRole.UserRole) != self.current_course_id:
            self._selection_changed(selected)

    def _selection_changed(self, item: QListWidgetItem | None) -> None:
        if item is None or item.isHidden():
            return
        for i in range(self.course_list.count()):
            other = self.course_list.item(i)
            self.course_list.itemWidget(other).set_selected(other is item)
        self.course_list.scrollToItem(item)
        self._display_course(self._courses[item.data(Qt.ItemDataRole.UserRole)])

    def show_course(self, course_id: str) -> None:
        if course_id not in self._courses:
            self.reload()
        if course_id not in self._courses:
            if self.catalog_error_label.isHidden():
                self._show_list_error("该课程已不存在，请重新加载课程目录。")
            return
        selected = self.course_list.currentItem()
        if selected is None or selected.data(Qt.ItemDataRole.UserRole) != course_id:
            with QSignalBlocker(self.search):
                self.search.clear()
        self.view_stack.setCurrentWidget(self.browser)
        self._filter_courses(preferred=course_id, refresh=True)

    def _display_course(self, course: Course) -> None:
        focus = self.current_lesson_id if self.current_course_id == course.course_id else None
        self.current_course_id = course.course_id
        self.current_lesson_id = None
        self.detail_stack.setCurrentWidget(self.detail_view)
        self.course_title_label.setText(course.title)
        days = course.lesson_days
        percentage = self._percentages.get(course.course_id)
        self.course_progress.setValue(percentage or 0)
        self.course_percent.setText(f"{self.course_progress.value()}%")
        self.course_progress.setToolTip("按已完成的必修内容计算")
        self._recommended = None
        self._states = {}
        self.recommended_label.hide()
        self.version_notice_label.hide()
        self.view_new_content_button.hide()
        try:
            enrollment = self.progress.get_enrollment(course.course_id)
            self._states = self.progress.get_lesson_states(course.course_id)
            self._recommended = self.progress.get_next_lesson(course.course_id)
            self._start_label = "继续学习" if enrollment else "开始学习"
            if self._recommended is None:
                if enrollment and enrollment.status in {"paused", "archived"}:
                    self.recommended_label.setText("课程已暂停或归档，不提供自动下一课。可以手动打开课次。")
                else:
                    self.recommended_label.setText("暂无待学课次，可选择任意一天复习。")
                self.recommended_label.show()
            version = self.progress.get_version_status(course.course_id)
            if version and version.has_new_content:
                previous = "你曾完成旧版课程。" if version.completed_recorded_version else ""
                self.version_notice_label.setText(
                    f"课程有新内容。课程版本 {version.recorded_course_version} → "
                    f"{version.current_course_version}，内容版本 {version.recorded_content_version} → "
                    f"{version.current_content_version}。{previous}已保留历史进度。"
                )
                self.version_notice_label.show()
                self.view_new_content_button.setVisible(self._recommended is not None)
        except Exception as exc:
            self._log_progress_error(course, None, exc)
            self.recommended_label.setText("学习进度暂时无法读取，仍可浏览课程目录。")
            self.recommended_label.show()
        done = sum(state == "completed" for state in self._states.values())
        self.course_meta.setText(f"已完成 {done} / {len(days)} 天   ·   共 {course.estimated_sentences} 句"
                                 if self._states else f"共 {len(days)} 天   ·   {course.estimated_sentences} 句")
        self.course_progress.setVisible(percentage is not None)
        self.course_percent.setVisible(percentage is not None)
        self.locate_button.setVisible(self._recommended is not None)
        self._build_outline(course, days, focus)

    def _show_info(self) -> None:
        course = self._courses.get(self.current_course_id)
        if course is None:
            return
        goals = "\n".join(f"• {goal}" for goal in course.learning_goals)
        try:
            summary = self.progress.get_course_progress(course.course_id)
            progress = (
                f"已完成 {summary.completed_required_items} / {summary.total_required_items} 项"
                f"（{summary.completion_percentage:.0f}%）"
            )
        except Exception as exc:
            self._log_progress_error(course, None, exc)
            progress = "进度暂时无法读取"
        box = QMessageBox(self)
        box.setWindowTitle(course.title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"{course.description}\n\n学习目标\n{goals}\n\n{progress}")
        box.exec()

    def _locate_current(self) -> None:
        if self._recommended:
            self._reset_filters()
            key = self._recommended.lesson_id
            self.stages[self._lesson_index[key][0]].header.setChecked(True)
            self._filter_outline()
            self._scroll_to(self.lesson_rows[key])

    def _reset_filters(self) -> None:
        with QSignalBlocker(self.lesson_search), QSignalBlocker(self.outline_filter):
            self.lesson_search.clear()
            self.outline_filter.setCurrentIndex(0)

    def _clear_outline(self) -> None:
        self.lesson_rows.clear()
        self.stages.clear()
        self._expanded.clear()
        self._lesson_index.clear()
        self._unit_labels.clear()
        self._reset_filters()
        old = self.outline.takeWidget()
        if old is not None:
            old.hide()
            old.deleteLater()

    def _build_outline(self, course: Course, days: dict[str, int], focus: str | None) -> None:
        self._clear_outline()
        try:
            study = self.progress.history.summaries(course, self._states)
        except Exception as exc:
            self._log_progress_error(course, None, exc)
            study = {}
        try:
            last_lesson = self.progress.history.last_lesson(course)
        except Exception as exc:
            self._log_progress_error(course, None, exc)
            last_lesson = None
        focus = focus or last_lesson
        content = QWidget()
        content.setObjectName("CourseUnits")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(10)
        target = self._recommended
        wanted = focus if focus in days else (target.lesson_id if target else next(iter(days), None))
        for level in course.levels:
            lessons = [lesson for unit in level.units for lesson in unit.lessons]
            completed = sum(self._states.get(lesson.lesson_id) == "completed" for lesson in lessons)
            title = re.sub(r"^Level\s*\d+\s*[：:]\s*", "", level.title, flags=re.I)
            panel = StagePanel(f"{level.order:02d}    {title}", completed, len(lessons))
            self.stages[level.level_id] = panel
            layout.addWidget(panel)
            panel.header.toggled.connect(partial(self._remember_stage, level.level_id))
            for unit in level.units:
                if len(level.units) > 1 and unit.lessons:
                    caption = QLabel(f"第 {unit.order} 单元   ·   {unit.title}")
                    caption.setTextFormat(Qt.PlainText)
                    caption.setProperty("role", "course-meta")
                    caption.setContentsMargins(16, 8, 8, 5)
                    caption.setWordWrap(True)
                    self._unit_labels[unit.unit_id] = caption
                    panel.rows.addWidget(caption)
                for lesson in unit.lessons:
                    key = lesson.lesson_id
                    state = self._states.get(key, "unknown")
                    current = lesson == target
                    row = LessonRow(
                        lesson, state, _ITEM_STATUS_TEXT.get(state, "状态不可用"),
                        day_number=days[key], primary=self._start_label if current else "",
                    )
                    if key == last_lesson:
                        row.setProperty("lastStudied", True)
                        row.setToolTip("上次学习 · " + row.toolTip())
                    stats = study.get(lesson.stable_key)
                    row.badge = None
                    if state == "completed" and stats and stats.count:
                        row.badge = LessonBadge(lesson.title, stats, partial(
                            self._set_mastered, course.stable_key, lesson.stable_key))
                        row.layout().insertWidget(row.layout().indexOf(row.action), row.badge)
                        if stats.pending:
                            row.action.setText("继续复习")
                            row.action.setAccessibleName("继续复习 · " + lesson.title)
                        row.action.setFixedWidth(76)
                    row.write = QPushButton("看中写英")
                    row.write.setObjectName("CourseLink")
                    row.write.setAccessibleName("看中写英 · " + lesson.title)
                    row.write.setEnabled(row.action.isEnabled())
                    row.write.setCursor(Qt.PointingHandCursor)
                    row.write.clicked.connect(partial(self._start_row, course.course_id, key, "writing"))
                    row.layout().insertWidget(row.layout().indexOf(row.badge or row.action), row.write)
                    self.lesson_rows[key] = row
                    text = " ".join((title, unit.title, lesson.title)).casefold()
                    self._lesson_index[key] = (level.level_id, unit.unit_id, days[key], text)
                    row.clicked.connect(partial(self.show_lesson, course.course_id, key))
                    mode = "recommended" if current else "review" if state == "completed" else "manual"
                    row.action.clicked.connect(partial(self._start_row, course.course_id, key, mode))
                    panel.rows.addWidget(row)
            # Keep a one-day introductory stage in sight, without opening long completed chapters.
            if any(lesson.lesson_id == wanted or lesson == target for lesson in lessons) or len(lessons) == completed == 1:
                panel.header.setChecked(True)
        self.no_match = QLabel("没有匹配的课时，试试其他关键词或切换到全部目录。")
        self.no_match.setProperty("role", "course-meta")
        self.no_match.setAlignment(Qt.AlignCenter)
        self.no_match.setWordWrap(True)
        self.no_match.hide()
        layout.addWidget(self.no_match)
        layout.addStretch(1)
        self._size_rows()
        self.outline.setWidget(content)
        if wanted in self.lesson_rows:
            self._scroll_to(self.lesson_rows[wanted])

    def _set_mastered(self, course_key, lesson_key, stats, enabled):
        try:
            return self.progress.history.set_mastered(course_key, lesson_key, stats, enabled)
        except Exception as exc:
            self._logger.warning("Lesson flag not saved: %s", type(exc).__name__)
            self._show_list_error("熟练标记未能保存，请重新加载后再试。")
            return None

    def _remember_stage(self, key: str, opened: bool) -> None:
        if self.lesson_search.text().strip() or self.outline_filter.currentIndex():
            return
        if opened:
            self._expanded.add(key)
        else:
            self._expanded.discard(key)

    def _filter_outline(self) -> None:
        query = self.lesson_search.text().strip().casefold()
        day = re.fullmatch(r"(?:day|第)?\s*0*(\d{1,6})\s*天?", query)
        status = self.outline_filter.currentIndex()
        filtered = bool(query or status)
        stages, units = set(), set()
        for key, (level, unit, number, text) in self._lesson_index.items():
            matches = number == int(day[1]) if day else query in text
            completed = self._states.get(key) == "completed"
            visible = matches and (not status or completed == (status == 2))
            self.lesson_rows[key].setVisible(visible)
            if visible:
                stages.add(level)
                units.add(unit)
        for key, label in self._unit_labels.items():
            label.setVisible(key in units)
        for key, panel in self.stages.items():
            panel.setVisible(not filtered or key in stages)
            panel.header.setChecked(key in stages if filtered else key in self._expanded)
        self.no_match.setVisible(filtered and not stages)
        self.outline.verticalScrollBar().setValue(0)

    def _scroll_to(self, widget: QWidget) -> None:
        def reveal() -> None:
            if self.outline.isAncestorOf(widget):
                self.outline.ensureWidgetVisible(widget, 0, 12)

        QTimer.singleShot(0, widget, reveal)

    def _start_row(self, course_id: str, lesson_id: str, mode: str) -> None:
        if course_id != self.current_course_id:
            return
        if mode == "recommended":
            try:
                target = self.progress.get_next_lesson(course_id)
            except Exception as exc:
                self._log_progress_error(self._courses[course_id], None, exc)
                self._show_list_error("无法读取推荐进度，请重新加载课程。")
                return
            if target is None or target.lesson_id != lesson_id:
                self.reload()
                return
        self.lesson_start_requested.emit(course_id, lesson_id, mode)

    def show_lesson(self, course_id: str, lesson_id: str) -> None:
        try:
            course = self.courses.get_course(course_id)
        except Exception as exc:
            self._log_course_read_error(course_id, exc)
            self._show_list_error(f"课程目录暂时无法读取：{exc}。请重新加载。")
            return
        found = self._find_lesson(course, lesson_id) if course else None
        if course is None or found is None:
            self._show_list_error(
                f"课次 {lesson_id!r} 已不存在，课程内容可能已刷新。请返回课程列表重新加载。"
            )
            return
        unit, lesson = found
        self.current_course_id = course_id
        self.current_lesson_id = lesson_id
        self.lesson_title_label.setText(f"第 {unit.order} 单元  ·  第 {course.lesson_days[lesson_id]} 天    {lesson.title}")
        self.lesson_description_label.setText(lesson.description or "本课暂无补充说明。")
        self.lesson_goals_label.setText(
            "学习目标：\n" + ("\n".join(f"• {goal}" for goal in lesson.learning_goals) or "• 完成本课句子练习")
        )
        activity_types = "、".join(
            dict.fromkeys(
                _ACTIVITY_TYPE_TEXT.get(activity.activity_type, activity.activity_type)
                for activity in lesson.activities
            )
        ) or "句子打字"
        self.lesson_counts_label.setText(
            f"新句 {len(lesson.new_sentence_ids)} · 复习句 {len(lesson.review_sentence_ids)} · 活动 {activity_types}"
        )
        self.lesson_items.clear()
        self.lesson_error_label.setText("")
        referenced_ids = self._lesson_sentence_ids(lesson)
        sentences = {sentence.sentence_id: sentence for sentence in unit.sentences}
        missing = [sentence_id for sentence_id in referenced_ids if sentence_id not in sentences]
        if missing:
            self.lesson_error_label.setText(f"本课引用的内容不存在：{', '.join(missing)}。请重新加载课程。")
        for sentence_id in referenced_ids:
            sentence = sentences.get(sentence_id)
            if sentence is None:
                continue
            try:
                status_text = self._sentence_activity_status(course, lesson, sentence.sentence_id, sentence.stable_key)
            except Exception as exc:
                self._log_progress_error(course, lesson, exc, sentence.stable_key)
                status_text = "状态不可用"
            content_label = (
                "车标识别题（答案将在练习后显示）"
                if sentence.visual_prompt is not None and sentence.visual_prompt.hide_answer
                else sentence.english
            )
            QListWidgetItem(f"{sentence.order}. {content_label}  ·  {status_text}", self.lesson_items)
        states = {}
        try:
            summary = self.progress.get_lesson_progress(course_id, lesson_id)
            states = self.progress.get_lesson_states(course_id)
            state = states[lesson_id]
            self.lesson_progress_label.setText(
                f"当前进度：{summary.completed_required_items}/{summary.total_required_items}"
                f"（{summary.completion_percentage:.0f}%） · {_ITEM_STATUS_TEXT[state]}"
            )
            action = "继续学习" if state == "in_progress" else "开始学习"
            if summary.is_completed:
                info = self.progress.history.summaries(course, states)[lesson.stable_key]
                action = "继续复习" if info.pending else "重新复习"
            self.start_lesson_button.setText(action)
            self.start_lesson_button.setProperty("sessionMode", "review" if summary.is_completed else "manual")
        except Exception as exc:
            self._log_progress_error(course, lesson, exc)
            self.lesson_progress_label.setText("当前进度暂时无法读取。")
            self.start_lesson_button.setText("开始学习")
            self.start_lesson_button.setProperty("sessionMode", "manual")
        has_content = bool(referenced_ids) and not missing
        self.start_lesson_button.setEnabled(has_content)
        self.write_button.setEnabled(has_content)
        if not referenced_ids:
            self.lesson_error_label.setText("本课还没有可学习的句子。")
        self._configure_read_aloud(course, lesson, referenced_ids, sentences)
        paragraph = lesson_typing_paragraph(unit, lesson)
        self.paragraph_button.setVisible(bool(paragraph))
        self.paragraph_button.setEnabled(bool(paragraph))
        if paragraph:
            source = "本课练习段" if lesson.typing_paragraph else "本课新句连练"
            self.paragraph_button.setToolTip(f"{source} · {len(paragraph.split())} 词，连续输入即可")
        self.lesson_warning_label.setText(self._prerequisite_warning(course, lesson, states))
        self.view_stack.setCurrentWidget(self.lesson_view)

    def _return_to_current_course(self) -> None:
        if self.current_course_id:
            self.show_course(self.current_course_id)
        else:
            self.view_stack.setCurrentWidget(self.browser)

    def _emit_current_lesson(self) -> None:
        if self.current_course_id and self.current_lesson_id:
            mode = self.start_lesson_button.property("sessionMode") or "manual"
            self.lesson_start_requested.emit(
                self.current_course_id,
                self.current_lesson_id,
                str(mode),
            )

    def _emit_paragraph(self) -> None:
        if self.current_course_id and self.current_lesson_id:
            self.paragraph_requested.emit(self.current_course_id, self.current_lesson_id)

    def _emit_capability(self, capability: str) -> None:
        if self.current_course_id and self.current_lesson_id:
            self.capability_requested.emit(
                self.current_course_id, self.current_lesson_id, capability
            )

    def _configure_read_aloud(
        self,
        course: Course,
        lesson: CourseLesson,
        referenced_ids: tuple[str, ...],
        sentences: dict[str, CourseSentence],
    ) -> None:
        button = self.capability_buttons["tts"]
        button.setText("朗读")
        listening = any(activity.activity_type == "listening" for activity in lesson.activities)
        button.setVisible(listening)
        button.setEnabled(bool(referenced_ids))
        if not listening:
            return
        configured_ids = {
            sentence_id
            for activity in lesson.activities
            if self._progress_activity_type(activity.activity_type) == "review"
            for sentence_id in activity.sentence_ids
        }
        try:
            states = [
                self.progress.get_activity_progress(
                    course.course_id, sentences[sentence_id].stable_key, "review"
                ).status
                for sentence_id in (configured_ids or set(referenced_ids))
                if sentence_id in sentences
            ]
        except Exception as exc:
            self._log_progress_error(course, lesson, exc)
            button.setText("朗读 · 状态不可用")
            return
        if states and all(state == "completed" for state in states):
            button.setText("朗读 · 已完成")

    def _sentence_activity_status(
        self,
        course: Course,
        lesson: CourseLesson,
        sentence_id: str,
        item_stable_key: str,
    ) -> str:
        labels: list[str] = []
        for activity in lesson.activities:
            if sentence_id not in activity.sentence_ids:
                continue
            activity_type = self._progress_activity_type(activity.activity_type)
            state = self.progress.get_activity_progress(
                course.course_id, item_stable_key, activity_type
            ).status
            label = _ACTIVITY_TYPE_TEXT.get(activity.activity_type, activity.activity_type)
            labels.append(f"{label} {_ITEM_STATUS_TEXT.get(state, state)}")
        return " · ".join(labels) or "未开始"

    @staticmethod
    def _progress_activity_type(activity_type: str):
        return {
            "listening": "review",
            "reinforcement": "review",
            "fsrs": "review",
            "reading": "typing",
            "translation": "typing",
            "self_test": "typing",
        }.get(activity_type, activity_type)

    @staticmethod
    def _prerequisite_warning(course: Course, lesson: CourseLesson, states: dict[str, str]) -> str:
        for level in course.levels:
            for unit in level.units:
                for item in unit.lessons:
                    if item.lesson_id == lesson.lesson_id:
                        return ""
                    if item.lesson_id not in states:
                        return "前置课程状态暂时无法读取，仍可自由进入本课。"
                    if states[item.lesson_id] != "completed":
                        return "提示：前面的课程尚未全部完成。可以自由跳学，之前的进度会保留。"
        return ""

    @staticmethod
    def _lesson_sentence_ids(lesson: CourseLesson) -> tuple[str, ...]:
        result: list[str] = []
        seen: set[str] = set()
        candidates = [*lesson.new_sentence_ids, *lesson.review_sentence_ids]
        candidates.extend(
            sentence_id
            for activity in lesson.activities
            for sentence_id in activity.sentence_ids
        )
        for sentence_id in candidates:
            if sentence_id not in seen:
                result.append(sentence_id)
                seen.add(sentence_id)
        return tuple(result)

    @staticmethod
    def _find_lesson(
        course: Course,
        lesson_id: str,
    ) -> tuple[CourseUnit, CourseLesson] | None:
        for level in course.levels:
            for unit in level.units:
                for lesson in unit.lessons:
                    if lesson.lesson_id == lesson_id:
                        return unit, lesson
        return None

    def _show_list_error(self, message: str) -> None:
        self.catalog_error_label.setText(message)
        self.catalog_error_label.show()
        self.view_stack.setCurrentWidget(self.browser)

    def _log_progress_error(
        self,
        course: Course,
        lesson: CourseLesson | None,
        exc: Exception,
        item_stable_key: str | None = None,
    ) -> None:
        self._logger.error(
            "course UI state error course_id=%s course_stable_key=%s lesson_stable_key=%s item_stable_key=%s reason=%s",
            course.course_id,
            course.stable_key,
            lesson.stable_key if lesson else None,
            item_stable_key,
            exc,
        )

    def _log_course_read_error(self, course_id: str, exc: Exception) -> None:
        self._logger.error(
            "course UI content error course_id=%s path=%s reason=%s",
            course_id,
            self.courses.courses_root,
            exc,
        )


__all__ = ["CoursePage"]
