from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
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
from english_typing_trainer.branding import APP_NAME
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


class HomeActionCard(QFrame):
    def __init__(self, title: str, hint: str, icon: str) -> None:
        super().__init__()
        self.setObjectName("HomeQuickCard")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.action_button = QPushButton(navigation_icon(icon), title)
        self.action_button.setIconSize(QSize(19, 19))
        self.action_button.setToolTip(hint)
        self.action_button.setProperty("variant", "home-quick")
        self.action_button.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.action_button)


class ContinueLearningCard(QFrame):
    requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.target = None
        self.setObjectName("HomeContinueCard")
        self.setMinimumHeight(236)
        self.setMaximumHeight(252)

        root = QHBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(20)

        self.cover = QFrame()
        self.cover.setObjectName("HomeCourseCover")
        self.cover.setFixedWidth(142)
        cover_layout = QVBoxLayout(self.cover)
        cover_layout.setContentsMargins(16, 18, 16, 18)
        self.cover_icon = QLabel()
        cover_layout.addWidget(self.cover_icon)
        cover_layout.addStretch(1)
        self.cover_title = QLabel(APP_NAME)
        self.cover_title.setProperty("role", "home-cover-title")
        self.cover_title.setWordWrap(True)
        self.cover_meta = QLabel("每日学习")
        self.cover_meta.setProperty("role", "home-cover-meta")
        cover_layout.addWidget(self.cover_title)
        cover_layout.addWidget(self.cover_meta)
        cover_layout.addStretch(1)
        root.addWidget(self.cover)

        details = QVBoxLayout()
        details.setSpacing(7)
        self.kicker = QLabel("继续上次学习")
        self.kicker.setProperty("role", "home-kicker")
        self.course_title = ElidedLabel("home-course-title")
        self.location = QLabel("文章与内置课程都可以从这里继续")
        self.location.setProperty("role", "home-meta")
        self.lesson_title = ElidedLabel("home-lesson-title")
        details.addWidget(self.kicker, alignment=Qt.AlignmentFlag.AlignLeft)
        details.addWidget(self.course_title)
        details.addWidget(self.location)
        details.addWidget(self.lesson_title)
        details.addStretch(1)

        progress_row = QHBoxLayout()
        progress_row.setSpacing(10)
        progress_label = QLabel("完成进度")
        progress_label.setProperty("role", "home-meta")
        self.progress = QProgressBar()
        self.progress.setObjectName("HomeCourseProgress")
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(7)
        self.progress_percent = QLabel("0%")
        self.progress_percent.setProperty("role", "home-meta")
        progress_row.addWidget(progress_label)
        progress_row.addWidget(self.progress, stretch=1)
        progress_row.addWidget(self.progress_percent)
        details.addLayout(progress_row)

        footer = QHBoxLayout()
        self.remaining = QLabel("从任意内容开始")
        self.remaining.setProperty("role", "home-meta")
        self.action_button = QPushButton("继续学习")
        self.action_button.setMinimumWidth(112)
        self.action_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.action_button.setProperty("variant", "primary")
        self.action_button.clicked.connect(self.requested.emit)
        footer.addWidget(self.remaining)
        footer.addStretch(1)
        footer.addWidget(self.action_button)
        details.addLayout(footer)
        root.addLayout(details, stretch=1)

    def set_target(self, target: LearningTarget | None) -> None:
        self.target = target
        kind = target.kind if target else "reading"
        self.cover_icon.setPixmap(navigation_icon(kind, "#ffffff", 52).pixmap(52, 52))
        self.cover_title.setText(target.label if target else APP_NAME)
        self.cover_meta.setText({"reading": "READING", "typing": "TYPING", "course": "COURSE"}[kind])
        self.kicker.setText("上次学习" if target and target.studied_at else "推荐开始")
        self.course_title.setText(target.title if target else "选择一项学习内容")
        stamp = target.studied_at.strftime("%m-%d %H:%M") if target and target.studied_at else None
        self.location.setText(f"上次学习于 {stamp}" if stamp else "从第一课开始" if target else "文章与内置课程")
        self.lesson_title.setText(target.location if target else "打开文章库，开始今天的练习")
        progress = target.progress if target else 0
        self.progress.setValue(progress)
        self.progress_percent.setText(f"{progress}%")
        self.remaining.setText(target.detail if target else "可导入本地文章")
        if target and target.studied_at and target.resumable:
            self.action_button.setText("继续学习")
        else:
            self.action_button.setText(target.action if target else "打开文章库")
        self.action_button.setAccessibleName(
            f"{self.action_button.text()} {target.label} {target.title} {target.location}"
            if target else self.action_button.text()
        )


class HomeTaskRow(QFrame):
    requested = Signal()

    def __init__(self, badge: str, title: str, detail: str, action: str, tone: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("HomeTaskRow")
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 7, 0, 7)
        root.setSpacing(12)
        self.badge = QLabel(badge)
        self.badge.setObjectName("HomeTaskBadge")
        self.badge.setProperty("tone", tone)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setFixedSize(36, 36)
        text = QVBoxLayout()
        text.setSpacing(1)
        self.title_label = QLabel(title)
        self.title_label.setProperty("role", "home-task-title")
        self.detail_label = ElidedLabel("home-meta")
        self.detail_label.setText(detail)
        text.addWidget(self.title_label)
        text.addWidget(self.detail_label)
        self.status_label = QLabel("")
        self.status_label.setProperty("role", "home-task-status")
        self.action_button = QPushButton(action)
        self.action_button.setProperty("variant", "home-outline")
        self.action_button.clicked.connect(self.requested.emit)
        root.addWidget(self.badge)
        root.addLayout(text, stretch=1)
        root.addWidget(self.status_label)
        root.addWidget(self.action_button)

    def set_detail(self, detail: str, status: str, action: str) -> None:
        self.detail_label.setText(detail)
        self.status_label.setText(status)
        self.action_button.setText(action)
        self.action_button.setVisible(bool(action))


class WeeklyBarsWidget(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.values = [0.0] * 7
        self.setMinimumHeight(148)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_values(self, values: Sequence[float]) -> None:
        normalized = [max(0.0, float(value)) for value in values[:7]]
        self.values = normalized + [0.0] * (7 - len(normalized))
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = self.palette().window().color().lightness() < 128
        muted = QColor("#96afa1" if dark else "#496555")
        track = QColor("#2b4738" if dark else "#eaf6ef")
        fill = QColor("#50c878" if dark else "#3cb043")
        labels = ("一", "二", "三", "四", "五", "六", "日")
        maximum = max(max(self.values), 60.0)
        width = self.width() / 7.0
        chart_top = 22.0
        chart_bottom = max(chart_top + 12.0, self.height() - 28.0)
        usable_height = chart_bottom - chart_top
        painter.setPen(muted)
        small = painter.font()
        small.setPointSize(8)
        painter.setFont(small)
        for index, seconds in enumerate(self.values):
            center = width * index + width / 2.0
            bar_width = min(24.0, width * 0.34)
            painter.setBrush(track)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(QRectF(center - bar_width / 2, chart_top, bar_width, usable_height), 4, 4)
            bar_height = usable_height * min(1.0, seconds / maximum)
            if seconds > 0:
                painter.setBrush(fill)
                painter.drawRoundedRect(QRectF(center - bar_width / 2, chart_bottom - bar_height, bar_width, bar_height), 4, 4)
            painter.setPen(muted)
            painter.drawText(QRectF(center - width / 2, chart_bottom + 5, width, 20), Qt.AlignmentFlag.AlignCenter, labels[index])
            if seconds > 0:
                hours = seconds / 3600.0
                value_text = f"{hours:.1f}h" if hours >= 1 else f"{int(seconds / 60)}m" if seconds >= 60 else "<1m"
                painter.drawText(QRectF(center - width / 2, 0, width, 18), Qt.AlignmentFlag.AlignCenter, value_text)


class WeeklyLearningCard(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("HomePanel")
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(4)
        header = QHBoxLayout()
        title = QLabel("本周学习")
        title.setProperty("role", "home-section-title")
        self.total_label = QLabel("本周累计 0 分钟")
        self.total_label.setProperty("role", "home-meta")
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.total_label)
        self.bars = WeeklyBarsWidget()
        self.compare_label = QLabel("开始记录本周的有效学习时间")
        self.compare_label.setProperty("role", "home-meta")
        root.addLayout(header)
        root.addWidget(self.bars, stretch=1)
        root.addWidget(self.compare_label)

    def set_values(self, values: Sequence[float]) -> None:
        values = list(values[:7]) + [0.0] * max(0, 7 - len(values))
        total = sum(values)
        self.bars.set_values(values)
        self.total_label.setText(f"本周累计 {total / 3600:.1f} 小时" if total >= 3600 else f"本周累计 {int(total / 60)} 分钟" if total >= 60 or total == 0 else "本周累计不足 1 分钟")
        active_days = sum(1 for value in values if value > 0)
        self.compare_label.setText(f"本周已有 {active_days} 天开始学习" if active_days else "开始记录本周的有效学习时间")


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
    errors_requested = Signal()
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
        self.error_count: int | None = None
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
        layout.setContentsMargins(28, 16, 28, 20)
        layout.setSpacing(14)

        title = QLabel("学习首页")
        title.setProperty("role", "page-title")
        layout.addWidget(title)

        top = QGridLayout()
        top.setHorizontalSpacing(16)
        top.setVerticalSpacing(16)
        self.continue_card = ContinueLearningCard()
        self.daily_learning_card = DailyLearningCard()
        top.addWidget(self.continue_card, 0, 0)
        top.addWidget(self.daily_learning_card, 0, 1)
        top.setColumnStretch(0, 5)
        top.setColumnStretch(1, 4)
        layout.addLayout(top)

        middle = QGridLayout()
        middle.setHorizontalSpacing(16)
        middle.setVerticalSpacing(16)

        tasks_card = QFrame()
        tasks_card.setObjectName("HomePanel")
        tasks_layout = QVBoxLayout(tasks_card)
        tasks_layout.setContentsMargins(20, 14, 20, 14)
        tasks_layout.setSpacing(0)
        tasks_title = QLabel("今日学习任务")
        tasks_title.setProperty("role", "home-section-title")
        tasks_layout.addWidget(tasks_title)
        self.course_task = HomeTaskRow("课", "课程练习", "", "开始课程", "blue")
        self.review_task = HomeTaskRow("词", "单词复习", "读取今日待复习单词", "开始复习", "green")
        self.error_task = HomeTaskRow("错", "错键练习", "根据错误记录安排专项练习", "开始练习", "violet")
        for task in (self.course_task, self.review_task, self.error_task):
            tasks_layout.addWidget(task)
        middle.addWidget(tasks_card, 0, 0)

        self.weekly_card = WeeklyLearningCard()
        middle.addWidget(self.weekly_card, 0, 1)

        shortcuts = QHBoxLayout()
        shortcuts.setSpacing(10)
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
        layout.addLayout(shortcuts)
        middle.setColumnStretch(0, 5)
        middle.setColumnStretch(1, 4)
        layout.addLayout(middle)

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
        self.error_task.requested.connect(self.errors_requested.emit)

    def update_dashboard(self, data: LearningDashboard, goal_minutes: int, weekly_seconds: Sequence[float]) -> None:
        self.daily_learning_card.update_dashboard(data, goal_minutes)
        self.weekly_card.set_values(weekly_seconds)

    def _resume_course(self) -> None:
        if self.course_target:
            self.resume_requested.emit(self.course_target)
        else:
            self.courses_requested.emit()

    def update_content(self, primary: LearningTarget | None, course: LearningTarget | None,
                       recent: Sequence[LearningTarget]) -> None:
        self.continue_card.set_target(primary)
        self.article_card.setVisible(primary is not None)
        self.course_target = course if course != primary else None
        self.course_task.setVisible(self.course_target is not None)
        if (task := self.course_target) is not None:
            self.course_task.set_detail(
                f"{task.title} · {task.location}", f"{task.progress}%", task.action
            )
        # Avoid a second link to either promoted target. Reading and typing
        # bookmarks for the same article remain independent destinations.
        self.recent_card.set_items([item for item in recent if item not in (primary, self.course_target)])

    def _open_review(self) -> None:
        if self.review_count == 0:
            self.vocabulary_requested.emit()
        else:
            self.fsrs_review_requested.emit()

    def update_tasks(self, *, cards: int | None, errors: int | None) -> None:
        if cards is None:
            self.review_task.set_detail("复习数量暂不可用", "", "开始复习")
        elif cards:
            self.review_task.set_detail("拼写和词义复习", f"{cards} 张卡片", "开始复习")
        else:
            self.review_task.set_detail("当前没有待复习卡片", "", "")
        self.review_count = cards
        self.error_count = errors
        if errors is None:
            self.error_task.set_detail("错误记录暂不可用", "", "专项练习")
        elif errors:
            self.error_task.set_detail("用近 7 天的错键生成练习", f"{errors} 次错误", "生成练习")
        else:
            self.error_task.set_detail("近 7 天没有错键记录", "", "")
