"""Controls for the course index and searchable, continuous outline."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy,
    QToolButton, QVBoxLayout, QWidget,
)

from english_typing_trainer.courses.models import Course, CourseLesson
from english_typing_trainer.ui.navigation_icons import navigation_icon


_COVERS = {
    "ai-large-models": ("chip", "#0b6623"),
    "global-car-logos": ("car", "#008457"),
    "crypto-blockchain-english": ("blocks", "#728c69"),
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
        row.setContentsMargins(11, 7, 10, 7)
        row.setSpacing(10)
        icon, color = _COVERS.get(course.course_id, ("course", "#728c69"))
        tile = QLabel()
        color, tint = {
            "chip": ("#195a81", "#e4f2fb"), "car": ("#845220", "#fff2da"),
            "blocks": ("#31627c", "#e2f3f7"), "coffee": ("#954516", "#fff0e4"),
            "pen": ("#276283", "#e8f1fc"), "reading": ("#097038", "#dbf5df"),
        }.get(icon, (color, "#e6f2e9"))
        tile.setFixedSize(42, 42)
        tile.setStyleSheet(f"background:{tint};border-radius:9px;")
        tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tile.setPixmap(navigation_icon(icon, color, 29).pixmap(29, 29))
        row.addWidget(tile)
        text = QVBoxLayout()
        text.setSpacing(4)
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


class _LessonMark(QWidget):
    def __init__(self, state: str, current: bool) -> None:
        super().__init__()
        self.setFixedWidth(24)
        self.setObjectName("CourseNode")
        self.state = state
        self.current = current

    def paintEvent(self, event) -> None:
        x, y = self.width() / 2, self.height() / 2
        center = QPointF(x, y)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            radius = 10
            if self.state == "completed":
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#00a86b"))
                p.drawEllipse(center, 10, 10)
                pen = QPen(QColor("#ffffff"), 2)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawLine(QPointF(x - 4, y), QPointF(x - 1, y + 3))
                p.drawLine(QPointF(x - 1, y + 3), QPointF(x + 4, y - 3))
            elif self.current:
                jade = QColor("#00a86b")
                p.setPen(QPen(jade, 1.8))
                p.drawEllipse(center, radius, radius)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(jade)
                p.drawPolygon(QPolygonF([QPointF(x-3, y-5), QPointF(x+5, y), QPointF(x-3, y+5)]))
            else:
                p.setPen(QPen(QColor("#9ab1a4"), 1.7))
                p.drawEllipse(center, radius, radius)


class LessonRow(QToolButton):
    """Click a title for details or its separate action for immediate practice."""

    def __init__(
        self, lesson: CourseLesson, state: str, status: str, *,
        day_number: int, primary: str,
    ) -> None:
        super().__init__()
        self.setObjectName("CourseLesson")
        self.setProperty("current", bool(primary))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        label = f"第 {day_number} 天"
        self.setAccessibleName(f"{label} {lesson.title}，{status}，查看详情")
        self.setToolTip(
            f"{lesson.title} · {status}\n新句 {len(lesson.new_sentence_ids)}  ·  "
            f"复习句 {len(lesson.review_sentence_ids)}\n点击查看本课详情"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 14, 0)
        layout.setSpacing(12)
        layout.addWidget(_LessonMark(state, bool(primary)))
        day = QLabel(label)
        day.setProperty("role", "course-day")
        day.setMinimumWidth(63)
        layout.addWidget(day)
        self.title_label = _title(lesson.title, "course-lesson-title")
        layout.addWidget(self.title_label, 1)
        verb = primary or ("复习" if state == "completed" else "开始")
        self.action = QPushButton(verb)
        self.action.setObjectName("CourseStart" if primary else "CourseLink")
        self.action.setAccessibleName(f"{verb} · {lesson.title}")
        self.action.setCursor(Qt.CursorShape.PointingHandCursor)
        self.action.setEnabled(bool(lesson.new_sentence_ids or lesson.review_sentence_ids
                                    or any(a.sentence_ids for a in lesson.activities)))
        layout.addWidget(self.action)
        for i in range(layout.count()):
            child = layout.itemAt(i).widget()
            if child is not self.action:
                child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


class StagePanel(QFrame):
    def __init__(self, title: str, completed: int, total: int) -> None:
        super().__init__()
        self.setObjectName("CourseUnit")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        self.header = QToolButton()
        self.header.setObjectName("CourseUnitHeader")
        self.header.setCheckable(True)
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header.setEnabled(bool(total))
        self.header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.header.setAccessibleName(title)
        self.header.setToolTip(title)
        heading = QHBoxLayout(self.header)
        heading.setContentsMargins(14, 0, 16, 0)
        heading.setSpacing(14)
        self.chevron = QLabel()
        self.label = _title(title, "course-unit-title")
        self.count = QLabel(f"{completed} / {total}" if total else "内容待补充")
        for child in (self.chevron, self.label, self.count):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            heading.addWidget(child, int(child is self.label))
        layout.addWidget(self.header)
        self.body = QWidget()
        self.body.setObjectName("CourseUnitBody")
        self.rows = QVBoxLayout(self.body)
        self.rows.setContentsMargins(1, 0, 1, 1)
        self.rows.setSpacing(0)
        layout.addWidget(self.body)
        self.header.toggled.connect(self._toggle)
        self._toggle(False)

    def _toggle(self, expanded: bool) -> None:
        self.body.setVisible(expanded)
        icon = "chevron-down" if expanded else "chevron-right"
        self.chevron.setPixmap(navigation_icon(icon, "#728c69", 18).pixmap(18, 18))
