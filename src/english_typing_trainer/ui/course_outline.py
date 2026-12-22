"""Controls for the course index and per-unit learning timeline."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy,
    QToolButton, QVBoxLayout, QWidget,
)

from english_typing_trainer.courses.models import Course, CourseLesson, CourseUnit
from english_typing_trainer.ui.navigation_icons import navigation_icon


_COVERS = {
    "ai-large-models": ("chip", "#3679ee"),
    "global-car-logos": ("car", "#219666"),
    "crypto-blockchain-english": ("blocks", "#df930c"),
}


def _title(text: str, role: str) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setProperty("role", role)
    label.setToolTip(text)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return label


class CourseListCard(QFrame):
    def __init__(self, course: Course, status: str, percentage: int | None) -> None:
        super().__init__()
        self.setObjectName("CourseListCard")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setProperty("selected", False)
        row = QHBoxLayout(self)
        row.setContentsMargins(15, 10, 14, 10)
        row.setSpacing(14)
        icon, color = _COVERS.get(course.course_id, ("course", "#7469c7"))
        tile = QLabel()
        tile.setFixedSize(44, 44)
        tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tile.setStyleSheet(f"background:{color}; border-radius:10px;")
        tile.setPixmap(navigation_icon(icon, "#ffffff", 26).pixmap(26, 26))
        row.addWidget(tile)
        text = QVBoxLayout()
        text.setSpacing(5)
        self.title_label = _title(course.title, "course-card-title")
        self.title_label.setWordWrap(True)
        text.addWidget(self.title_label)
        details = f"{course.estimated_days} 天  ·  {status}"
        if percentage is not None and status == "学习中" and percentage:
            details = f"{course.estimated_days} 天  ·  已完成 {percentage}%"
        self.statistics_label = QLabel(details)
        self.statistics_label.setProperty("role", "course-card-statistics")
        text.addWidget(self.statistics_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("CourseCardProgress")
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(percentage or 0)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setVisible(percentage is not None and status != "未开始")
        text.addWidget(self.progress_bar)
        row.addLayout(text, 1)

    def set_selected(self, selected: bool) -> None:
        if self.property("selected") != selected:
            self.setProperty("selected", selected)
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()


class _TimelineNode(QWidget):
    def __init__(self, state: str, current: bool, first: bool, last: bool) -> None:
        super().__init__()
        self.setFixedWidth(24)
        self.setObjectName("CourseNode")
        self.state = state
        self.current = current
        self.first, self.last = first, last

    def paintEvent(self, event) -> None:
        x, y = self.width() / 2, self.height() / 2
        center = QPointF(x, y)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor("#99a9bf"), 1.3))
            radius = 10 if self.current or self.state == "completed" else 7
            if not self.first:
                p.drawLine(QPointF(x, 0), QPointF(x, y - radius))
            if not self.last:
                p.drawLine(QPointF(x, y + radius), QPointF(x, self.height()))
            if self.state == "completed":
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#129363"))
                p.drawEllipse(center, 10, 10)
                pen = QPen(QColor("#ffffff"), 2)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawLine(QPointF(x - 4, y), QPointF(x - 1, y + 3))
                p.drawLine(QPointF(x - 1, y + 3), QPointF(x + 4, y - 3))
            elif self.current:
                blue = QColor("#3679f5")
                p.setPen(QPen(blue, 1.8))
                p.drawEllipse(center, radius, radius)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(blue)
                p.drawEllipse(center, radius - 3, radius - 3)
            else:
                p.setPen(QPen(QColor("#95a3b6"), 1.7))
                p.drawEllipse(center, radius, radius)


class LessonRow(QToolButton):
    """Click a title for details or its separate action for immediate practice."""

    def __init__(
        self, lesson: CourseLesson, state: str, status: str, *,
        first: bool, last: bool, primary: str,
    ) -> None:
        super().__init__()
        self.setObjectName("CourseLesson")
        self.setProperty("current", bool(primary))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        label = f"第 {lesson.day} 天"
        self.setAccessibleName(f"{label} {lesson.title}，{status}，查看详情")
        self.setToolTip(
            f"{lesson.title} · {status}\n新句 {len(lesson.new_sentence_ids)}  ·  "
            f"复习句 {len(lesson.review_sentence_ids)}\n点击查看本课详情"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 14, 0)
        layout.setSpacing(16)
        layout.addWidget(_TimelineNode(state, bool(primary), first, last))
        day = QLabel(label)
        day.setProperty("role", "course-day")
        day.setMinimumWidth(57)
        layout.addWidget(day)
        self.title_label = _title(lesson.title, "course-lesson-title")
        layout.addWidget(self.title_label, 1)
        self.action = None
        if primary or state == "completed":
            self.action = QPushButton(primary or "复习")
            self.action.setObjectName("CourseStart" if primary else "CourseLink")
            self.action.setAccessibleName(f"{primary or '复习'} · {lesson.title}")
            self.action.setCursor(Qt.CursorShape.PointingHandCursor)
            layout.addWidget(self.action)
        else:
            # Reused sentences can give future lessons partial credit. Only
            # the recommended lesson is highlighted as the current one.
            if state not in {"not_started", "in_progress"}:
                badge = QLabel(status)
                badge.setProperty("role", "course-meta")
                layout.addWidget(badge)
            arrow = QLabel()
            arrow.setPixmap(navigation_icon("chevron-right", "#7488a5", 17).pixmap(17, 17))
            layout.addWidget(arrow)
        for i in range(layout.count()):
            child = layout.itemAt(i).widget()
            if child is not self.action:
                child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


class UnitPanel(QFrame):
    expanded = Signal()

    def __init__(self, unit: CourseUnit) -> None:
        super().__init__()
        self.setObjectName("CourseUnit")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        self.header = QToolButton()
        self.header.setObjectName("CourseUnitHeader")
        self.header.setCheckable(True)
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header.setEnabled(bool(unit.lessons))
        self.header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        title = f"第 {unit.order} 单元    {unit.title}"
        if not unit.lessons:
            title += "  ·  内容待补充"
        self.header.setAccessibleName(title)
        self.header.setToolTip(unit.description or title)
        heading = QHBoxLayout(self.header)
        heading.setContentsMargins(18, 0, 16, 0)
        label = _title(title, "course-unit-title")
        label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        heading.addWidget(label, 1)
        self.chevron = QLabel()
        self.chevron.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        heading.addWidget(self.chevron)
        layout.addWidget(self.header)
        self.body = QWidget()
        self.body.setObjectName("CourseUnitBody")
        self.rows = QVBoxLayout(self.body)
        self.rows.setContentsMargins(6, 6, 6, 6)
        self.rows.setSpacing(0)
        layout.addWidget(self.body)
        self.header.toggled.connect(self._toggle)
        self._toggle(False)

    def _toggle(self, expanded: bool) -> None:
        self.body.setVisible(expanded)
        icon = "chevron-up" if expanded else "chevron-down"
        self.chevron.setPixmap(navigation_icon(icon, "#7589a6", 18).pixmap(18, 18))
        if expanded:
            self.expanded.emit()
