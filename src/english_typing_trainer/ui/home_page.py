from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from datetime import date
from english_typing_trainer.ui.study_art import StudyArt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from english_typing_trainer.models.learning import LearningDashboard
from english_typing_trainer.services.home_learning import LearningTarget
from english_typing_trainer.ui.navigation_icons import navigation_icon
from english_typing_trainer.ui.daily_learning_card import DailyLearningCard


class ElidedLabel(QLabel):
    """Keep long imported titles on one line and expose the complete text on hover."""

    def __init__(self, role: str) -> None:
        super().__init__()
        self._full_text = ""
        self.setProperty("role", role)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def setText(self, text: str) -> None:
        self._full_text = text
        self.setAccessibleName(text)
        self._fit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        visible = self.fontMetrics().elidedText(self._full_text, Qt.TextElideMode.ElideRight, self.width())
        super().setText(visible)
        self.setToolTip(self._full_text if visible != self._full_text else "")


def heading(text, size=21):
    label = QLabel(text)
    label.setStyleSheet(f"font-size:{size}px;font-weight:700;background:transparent")
    return label


class HomeActionCard(QFrame):
    def __init__(self, title, hint, icon):
        super().__init__()
        colors = {"article":"#28a047","reading":"#3889e4","typing":"#9968ef","course":"#eea51c",
                  "practice":"#ea5260","words":"#239347","history":"#398aee"}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        button = self.action_button = QPushButton()
        button.setObjectName("QuickDestination")
        button.setToolTip(hint)
        button.setAccessibleName(title)
        button.setCursor(Qt.PointingHandCursor)
        inner = QVBoxLayout(button)
        inner.setContentsMargins(2, 7, 2, 7)
        inner.setSpacing(3)
        symbol = QLabel()
        symbol.setPixmap(navigation_icon(icon, colors[icon], 30).pixmap(30,30))
        for label in (symbol, heading(title, 15)):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
            inner.addWidget(label, alignment=Qt.AlignCenter)
        layout.addWidget(button)


class ContinueLearningCard(QFrame):
    requested = Signal()

    def __init__(self):
        super().__init__()
        self.target = None
        self.setObjectName("HomePanel")
        root = QVBoxLayout(self)
        root.setContentsMargins(17,12,17,12)
        root.addWidget(heading("继续学习"))
        body = QHBoxLayout()
        body.setSpacing(13)
        body.addWidget(StudyArt("cover",118,100))
        body.addWidget(divider())
        details = QVBoxLayout()
        details.addStretch()
        self.course_title = ElidedLabel("home-course-title")
        self.course_title.setStyleSheet("font-size:20px;font-weight:bold;")
        self.lesson_title = ElidedLabel("home-meta")
        details.addWidget(self.course_title)
        details.addWidget(self.lesson_title)
        bar = QHBoxLayout()
        self.progress = progress_bar(100)
        self.progress_percent = QLabel()
        bar.addWidget(self.progress, 1)
        bar.addWidget(self.progress_percent)
        details.addLayout(bar)
        details.addStretch()
        body.addLayout(details, 1)
        self.action_button = QPushButton("继续学习")
        self.action_button.setProperty("variant", "home-outline")
        self.action_button.clicked.connect(self.requested.emit)
        body.addWidget(self.action_button)
        root.addLayout(body)

    def set_target(self, target):
        self.target = target
        self.course_title.setText(target.title if target else "选择学习内容")
        self.lesson_title.setText(target.location if target else "打开文章库，开始练习")
        value = target.progress if target else 0
        self.progress.setValue(value)
        self.progress_percent.setText(f"{value}%")
        self.action_button.setText(("继续学习" if target.studied_at and target.resumable else target.action)
                                   if target else "打开文章库")
        self.action_button.setToolTip(target.detail if target else "可导入本地文章")


def divider():
    line = QFrame()
    line.setFixedSize(1, 55)
    line.setStyleSheet("background:rgba(93,154,125,100)")
    return line


def progress_bar(maximum):
    bar = QProgressBar()
    bar.setObjectName("StudyProgress")
    bar.setRange(0,maximum)
    bar.setTextVisible(False)
    bar.setFixedHeight(9)
    return bar


class HomeTaskRow(QFrame):
    requested = Signal()

    def __init__(self, title, art):
        super().__init__()
        self.setObjectName("StudyReview" if art=="cards" else "StudyLesson")
        body = QHBoxLayout(self)
        body.setContentsMargins(9,5,12,5)
        body.setSpacing(13)
        body.addWidget(StudyArt(art,113,77))
        body.addWidget(divider())
        text = QVBoxLayout()
        text.setSpacing(3)
        text.addStretch()
        text.addWidget(heading(title,20))
        self.detail = ElidedLabel("study-detail")
        text.addWidget(self.detail)
        text.addStretch()
        body.addLayout(text,1)
        self.action_button = QPushButton()
        self.action_button.setObjectName("StudyStart")
        self.action_button.clicked.connect(self.requested.emit)
        body.addWidget(self.action_button)
        self.check = WeekMark()
        self.check.value = 2
        body.addWidget(self.check)
        self.status = QLabel()
        self.status.setObjectName("StudyDone")
        body.addWidget(self.status)

    def display(self, detail, action, active):
        self.detail.setText(detail)
        self.action_button.setVisible(active)
        self.action_button.setText(action + "  →")
        self.status.setText(action)
        self.status.setVisible(not active)
        self.check.setVisible(not active and action == "已完成")


class WeekMark(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(24,24)
        self.value = 0

    def paintEvent(self,event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            rect = QRectF(2,2,20,20)
            green = QColor("#198338")
            p.setPen(QPen(green if self.value else QColor("#b9cbc3"),2))
            p.drawEllipse(rect)
            if self.value:
                p.setPen(Qt.NoPen)
                p.setBrush(green)
                if self.value == 1:
                    p.drawPie(rect,90*16,-180*16)
                else:
                    p.drawEllipse(rect)
                    p.setPen(QPen(Qt.white,2.1,Qt.SolidLine,Qt.RoundCap))
                    p.drawLine(7,12,11,16)
                    p.drawLine(11,16,17,9)


class WeeklyLearningCard(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("HomePanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16,12,16,12)
        top = QHBoxLayout()
        top.addWidget(heading("本周记录"),1)
        self.weekday = QLabel()
        top.addWidget(self.weekday)
        layout.addLayout(top)
        grid = QGridLayout()
        grid.setHorizontalSpacing(3)
        grid.addWidget(QLabel("任务完成"),2,0)
        grid.addWidget(QLabel("时长打卡"),4,0)
        for r in (1,3):
            rule = QFrame()
            rule.setFixedHeight(1)
            rule.setStyleSheet("background:rgba(93,154,125,75)")
            grid.addWidget(rule,r,0,1,8)
        self.marks = [[],[]]
        for i,day in enumerate("一二三四五六日",1):
            grid.addWidget(QLabel(day),0,i,Qt.AlignCenter)
            for row in range(2):
                mark = WeekMark()
                self.marks[row].append(mark)
                grid.addWidget(mark,2*(row+1),i,Qt.AlignCenter)
        layout.addLayout(grid)

    def display(self, row, values, seconds=None):
        for i, mark in enumerate(self.marks[row]):
            mark.value = values[i] if i<len(values) else 0
            mark.setToolTip(f"完成 {mark.value}/2 项任务" if row==0 else f"学习 {int(seconds[i]//60)} 分钟")
            mark.update()


class RecentLearningCard(QFrame):
    requested = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("HomePanel")
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 14)
        root.setSpacing(0)
        title = QLabel("最近学习")
        title.setProperty("role", "home-section-title")
        root.addWidget(title)
        self.empty = QLabel("其他精读、打字和课程记录会出现在这里。")
        self.empty.setProperty("role", "home-meta")
        root.addSpacing(6)
        root.addWidget(self.empty)
        self.items: list[LearningTarget] = []
        self.rows = []
        for index in range(3):
            row_frame = QFrame()
            row_frame.setObjectName("HomeRecentRow")
            row = QHBoxLayout(row_frame)
            row.setContentsMargins(0, 8, 0, 8)
            row.setSpacing(12)
            name = ElidedLabel("home-task-title")
            meta = QLabel("")
            meta.setProperty("role", "home-meta")
            progress = QProgressBar()
            progress.setObjectName("HomeRecentProgress")
            progress.setRange(0, 100)
            progress.setValue(0)
            progress.setTextVisible(False)
            progress.setFixedWidth(130)
            progress.setFixedHeight(6)
            percent = QLabel("")
            percent.setProperty("role", "home-meta")
            row.addWidget(name, stretch=2)
            row.addWidget(meta, stretch=2)
            row.addWidget(progress)
            percent.setFixedWidth(45)
            row.addWidget(percent)
            button = QPushButton()
            button.setProperty("variant", "home-outline")
            button.clicked.connect(lambda checked=False, i=index: self.requested.emit(self.items[i]))
            row.addWidget(button)
            row.addSpacing(40)
            root.addWidget(row_frame)
            self.rows.append((row_frame, name, meta, progress, percent, button))

    def set_items(self, items: Sequence[LearningTarget]) -> None:
        self.items = list(items)
        self.empty.setVisible(not items)
        for index, widgets in enumerate(self.rows):
            frame, name, meta, progress, percent, button = widgets
            frame.setVisible(index < len(items))
            if index >= len(items):
                continue
            item = items[index]
            name.setText(item.title)
            meta.setText(f"{item.label}   ·   {item.studied_at:%m-%d %H:%M}")
            progress.setValue(item.progress)
            percent.setText(f"{item.progress}%")
            button.setText(item.action)
            button.setAccessibleName(f"{item.action} {item.title}")


class HomePage(QWidget):
    resume_requested = Signal(object)
    article_library_requested = Signal()
    chinese_typing_requested = Signal()
    reading_requested = Signal()
    courses_requested = Signal()
    special_practice_requested = Signal()
    vocabulary_requested = Signal()
    fsrs_review_requested = Signal()
    history_requested = Signal()
    statistics_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.review_count: int | None = None
        self.course_target: LearningTarget | None = None
        self.scroll = QScrollArea()
        self.scroll.setObjectName("HomeScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll)

        content = QWidget()
        content.setObjectName("HomeContent")
        self.scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(22,12,22,18)
        layout.setSpacing(12)
        layout.addWidget(heading("学习首页", 28))
        grid = QGridLayout()
        grid.setSpacing(12)
        self.continue_card = ContinueLearningCard()
        self.daily_learning_card = DailyLearningCard()
        self.weekly_card = WeeklyLearningCard()
        self.tasks_card = QFrame()
        self.tasks_card.setObjectName("HomePanel")
        tasks = QVBoxLayout(self.tasks_card)
        tasks.setContentsMargins(12,10,12,10)
        tasks.setSpacing(9)
        title = QHBoxLayout()
        title.addWidget(heading("今日任务",23),1)
        self.task_count = QLabel()
        self.task_count.setObjectName("StudyPill")
        self.task_progress = progress_bar(2)
        self.task_progress.setFixedWidth(116)
        title.addWidget(self.task_count)
        title.addWidget(self.task_progress)
        tasks.addLayout(title)
        self.review_task = HomeTaskRow("单词复习","cards")
        self.course_task = HomeTaskRow("课程学习","book")
        tasks.addWidget(self.review_task)
        tasks.addWidget(self.course_task)
        grid.addWidget(self.tasks_card,0,0)
        grid.addWidget(self.daily_learning_card,0,1)
        grid.addWidget(self.continue_card,1,0)
        grid.addWidget(self.weekly_card,1,1)
        grid.setColumnStretch(0, 59)
        grid.setColumnStretch(1, 41)
        layout.addLayout(grid)
        panel = QFrame()
        panel.setObjectName("HomePanel")
        section = QVBoxLayout(panel)
        section.setContentsMargins(14,10,14,12)
        section.addWidget(heading("快捷入口"))
        shortcuts = QHBoxLayout()
        shortcuts.setSpacing(9)
        self.article_card = HomeActionCard("文章库", "导入 TXT 或练习文章", "article")
        self.reading_card = HomeActionCard("英文精读", "粘贴英文文章，逐句阅读", "reading")
        self.chinese_typing_card = HomeActionCard("中文打字", "五笔整篇练习", "typing")
        self.course_card = HomeActionCard("内置课程", "浏览所有课程", "course")
        self.special_card = HomeActionCard("专项练习", "复习错词、错键和原句", "practice")
        self.vocabulary_card = HomeActionCard("学习本", "复习生词和收藏句子", "words")
        self.history_card = HomeActionCard("练习记录", "查看最近成绩", "history")
        for card in (
            self.article_card, self.reading_card, self.chinese_typing_card,
            self.course_card, self.special_card, self.vocabulary_card, self.history_card,
        ):
            shortcuts.addWidget(card, stretch=1)
        section.addLayout(shortcuts)
        layout.addWidget(panel)

        self.recent_card = RecentLearningCard()
        layout.addWidget(self.recent_card)

        layout.addStretch(1)
        self.continue_card.requested.connect(lambda: self.resume_requested.emit(self.continue_card.target))
        self.recent_card.requested.connect(self.resume_requested.emit)
        self.article_card.action_button.clicked.connect(self.article_library_requested.emit)
        self.reading_card.action_button.clicked.connect(self.reading_requested.emit)
        self.chinese_typing_card.action_button.clicked.connect(self.chinese_typing_requested.emit)
        self.course_card.action_button.clicked.connect(self.courses_requested.emit)
        self.special_card.action_button.clicked.connect(self.special_practice_requested.emit)
        self.vocabulary_card.action_button.clicked.connect(self.vocabulary_requested.emit)
        self.history_card.action_button.clicked.connect(self.history_requested.emit)
        self.course_task.requested.connect(self._resume_course)
        self.review_task.requested.connect(self._open_review)

    def update_dashboard(self, data, goal_minutes, weekly_seconds):
        self.daily_learning_card.update_dashboard(data, goal_minutes)
        self.weekly_card.weekday.setText("周"+"一二三四五六日"[date.fromisoformat(data.date).weekday()])
        self.weekly_card.display(1, [2*int(v) for v in data.week_track], weekly_seconds)

    def _resume_course(self) -> None:
        if self.course_target:
            self.resume_requested.emit(self.course_target)
        else:
            self.courses_requested.emit()

    def update_content(self, primary: LearningTarget | None, course: LearningTarget | None,
                       recent: Sequence[LearningTarget]) -> None:
        self.continue_card.set_target(primary)
        self.course_target = course if course != primary else None
        # Avoid a second link to either promoted target. Reading and typing
        # bookmarks for the same article remain independent destinations.
        self.recent_card.set_items([item for item in recent if item not in (primary, self.course_target)])

    def _open_review(self):
        self.fsrs_review_requested.emit()

    def update_tasks(self, state, lessons, week, weekday):
        self.review_count = state.available
        self.review_task.display(state.detail, state.action, state.available > 0)
        self.course_task.display(f"今天已完成 {lessons} 节课" if lessons else "今天至少完整学完一节课",
                                 "已完成" if lessons else "去学习" if self.course_target else "选课", not lessons)
        total = week[weekday]
        self.task_count.setText("今日任务全部完成  2 / 2" if total == 2 else f"已完成 {total} / 2")
        self.task_progress.setValue(total)
        self.weekly_card.display(0, week)
