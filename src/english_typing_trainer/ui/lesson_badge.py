"""Non-modal lesson history and manual proficiency controls."""
from PySide6.QtCore import QEvent, QPoint, QTimer, Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from english_typing_trainer.ui.navigation_icons import navigation_icon


def _time(seconds):
    if seconds < 60:
        return f"{seconds:.1f} 秒"
    minutes, seconds = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return (f"{hours} 小时 " if hours else "") + f"{minutes} 分 {seconds} 秒"


class LessonDetails(QFrame):
    def __init__(self, badge):
        super().__init__(badge, Qt.ToolTip | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedWidth(304)
        wrapper = QVBoxLayout(self)
        wrapper.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("LessonDetails")
        wrapper.addWidget(card)
        layout = QGridLayout(card)
        layout.setContentsMargins(19, 16, 19, 15)
        layout.setHorizontalSpacing(12)
        layout.setVerticalSpacing(8)
        stats = badge.stats

        def label(text, role=""):
            result = QLabel(text)
            result.setTextFormat(Qt.PlainText)
            result.setProperty("role", role)
            result.setWordWrap(True)
            return result

        layout.addWidget(label(badge.title, "lesson-heading"), 0, 0, 1, 2)
        fields = [
            ("累计学习", f"{stats.count} 遍"),
            ("首次学习", stats.first or "暂无记录"),
            ("最近学习", stats.last or "暂无记录"),
            ("累计用时", _time(stats.active_seconds) if stats.measured else "暂无记录"),
            ("平均正确率", f"{stats.average:.1f}%" if stats.measured else "暂无记录"),
        ]
        for i, (name, value) in enumerate(fields, 1):
            layout.addWidget(label(name, "lesson-muted"), i, 0)
            v = label(value, "lesson-value")
            v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            layout.addWidget(v, i, 1)
        layout.setColumnStretch(1, 1)
        note = "用时按完整练习的有效输入时间统计"
        if stats.measured < stats.count:
            note = ("旧进度只计可确认的完成遍数。用时和正确率"
                    + (f"仅统计有记录的 {stats.measured} 遍。" if stats.measured else "暂无完整记录。"))
        layout.addWidget(label(note, "lesson-muted"), 6, 0, 1, 2)
        layout.addWidget(label("点击标签" + badge.action_text, "lesson-action"), 7, 0, 1, 2)
        self.ensurePolished()
        self.adjustSize()


class LessonBadge(QPushButton):
    def __init__(self, title, stats, toggle):
        super().__init__()
        self.title = title
        self.toggle_mastery = toggle
        self.popup = None
        self.setObjectName("LessonBadge")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(27)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 0, 10, 0)
        row.setSpacing(6)
        row.setAlignment(Qt.AlignCenter)
        self.symbol = QLabel()
        self.symbol.setFixedWidth(17)
        self.caption = QLabel()
        self.caption.setTextFormat(Qt.RichText)
        for widget in (self.symbol, self.caption):
            widget.setAttribute(Qt.WA_TransparentForMouseEvents)
            row.addWidget(widget)
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(self.show_details)
        self.clicked.connect(self._switch)
        self._update(stats)

    def _update(self, stats):
        self.stats = stats
        self.action_text = "取消已熟练" if stats.mastered else "标记为已熟练"
        prefix = "已熟练 · " if stats.mastered else "已学 "
        self.caption.setText(f"{prefix}<b style='font-size:16px'>{stats.count}</b> 遍")
        self.setAccessibleName(f"{self.title}，{prefix}{stats.count} 遍，{self.action_text}")
        self.setProperty("mastered", stats.mastered)
        for widget in (self, self.caption):
            widget.style().unpolish(widget)
            widget.style().polish(widget)
        self._icon()
        self.setFixedWidth(max(104, self.caption.sizeHint().width() + 48))

    def _icon(self):
        dark = self.palette().window().color().lightness() < 128
        color = ("#ffdc86" if dark else "#98701a") if self.stats.mastered else ("#b1dbbf" if dark else "#456950")
        icon = navigation_icon("trophy" if self.stats.mastered else "lesson-clock", color, 17)
        self.symbol.setPixmap(icon.pixmap(17, 17))

    def _switch(self):
        self._dismiss()
        stats = self.toggle_mastery(self.stats, not self.stats.mastered)
        if stats:
            self._update(stats)

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            return True
        if event.type() == QEvent.PaletteChange and hasattr(self, "stats"):
            self._icon()
        return super().event(event)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.delay.start(280)

    def leaveEvent(self, event):
        self._dismiss()
        super().leaveEvent(event)

    def hideEvent(self, event):
        self._dismiss()
        super().hideEvent(event)

    def _dismiss(self):
        self.delay.stop()
        if self.popup:
            self.popup.hide()
            self.popup.deleteLater()
            self.popup = None

    def show_details(self):
        if self.popup or not self.isVisible() or self.visibleRegion().isEmpty():
            return
        popup = self.popup = LessonDetails(self)
        origin = self.mapToGlobal(QPoint())
        area = self.screen().availableGeometry()
        x = min(area.right()-popup.width(), max(area.left(), origin.x()+self.width()-popup.width()))
        y = origin.y()+self.height()+7
        if y + popup.height() > area.bottom():
            y = origin.y()-popup.height()-7
        popup.move(x, max(area.top(), y))
        popup.show()
