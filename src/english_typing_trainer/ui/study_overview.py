"""Compact calendar overview. Historical charts and logs remain separate views."""
from datetime import timedelta
from math import ceil

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from english_typing_trainer.ui.navigation_icons import navigation_icon
from english_typing_trainer.ui.scrollable_page import ScrollablePage
from english_typing_trainer.ui.segmented_control import SegmentedControl
from english_typing_trainer.ui.study_art import StudyArt
from english_typing_trainer.ui.theme import resource_root


def _label(text, size, weight=400):
    label = QLabel(text)
    label.setStyleSheet(f"font-size:{size}px;font-weight:{weight};")
    return label


def _icon(name, size):
    if name == "clock":
        return StudyArt("clock", size + 6, size)
    label = QLabel()
    label.setPixmap(QIcon(str(resource_root() / "icons" / f"hub-{name}.svg")).pixmap(size, size))
    return label


class DailyMinutes(QWidget):
    """One bar per calendar day. Long histories are paged, never averaged."""
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(156)
        self.days = []
        self.setMouseTracking(True)
        self.setAccessibleName("每日学习时长，15 分钟自动打卡")

    def display(self, data, start, count, weekly):
        self.days = []
        self.weekly = weekly
        for i in range(start, min(start + count, data.days)):
            day = data.first + timedelta(days=i)
            self.days.append((day, data.seconds.get(day, 0)))
        self.update()

    def mouseMoveEvent(self, event):
        if self.days:
            slot = (self.width() - 122) / len(self.days)
            i = int(event.position().x() / max(1, slot))
            if 0 <= i < len(self.days):
                day, seconds = self.days[i]
                self.setToolTip(f"{day}   {int(seconds // 60)} 分 {int(seconds % 60)} 秒")
            else:
                self.setToolTip("")

    def paintEvent(self, event):
        if not self.days:
            return
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            bottom = self.height() - 32
            right = self.width() - 122
            slot = right / len(self.days)
            width = min(102, slot * .64)
            peak = max(20, max(s for _, s in self.days) / 60)
            scale = (bottom - 34) / peak
            ink = self.palette().windowText().color()
            font = self.font()
            line = bottom - 15 * scale
            for index, (day, seconds) in enumerate(self.days):
                middle = slot * (index + .5)
                height = seconds / 60 * scale
                grad = QLinearGradient(0, bottom - height, width / 2, bottom)
                grad.setColorAt(0, QColor("#52bc66" if seconds >= 900 else "#b6ecb6"))
                grad.setColorAt(1, QColor("#1b893c" if seconds >= 900 else "#89d491"))
                p.setBrush(grad)
                p.setPen(Qt.NoPen)
                if seconds:
                    r = min(width * .16, 9, height / 2)
                    p.drawRoundedRect(QRectF(middle-width/2, bottom-height, width, height), r, r)
                p.setPen(ink)
                font.setWeight(QFont.Weight.Normal)
                font.setPixelSize(16 if self.weekly else 13)
                p.setFont(font)
                if self.weekly or index % max(1, ceil(40/slot)) == 0:
                    label = "周" + "一二三四五六日"[day.weekday()] if self.weekly else day.strftime("%m/%d")
                    center = max(middle, p.fontMetrics().horizontalAdvance(label)/2)
                    p.drawText(QRectF(center-29, bottom+3, 58, 26), Qt.AlignCenter, label)
                if self.weekly or seconds:
                    font.setWeight(QFont.Weight.Bold)
                    font.setPixelSize(21 if self.weekly else 13)
                    p.setFont(font)
                    value = str(int(seconds // 60)) if seconds >= 60 or not seconds else "<1"
                    if p.fontMetrics().horizontalAdvance(value) < slot:
                        y = bottom - height - 32
                        if y < line < y + 30:
                            y = line - 30
                        p.drawText(QRectF(middle-slot/2, y, slot, 30), Qt.AlignCenter, value)
            p.setPen(QPen(QColor("#91c9a4"), 1.5, Qt.DashLine))
            p.drawLine(QPointF(0, line), QPointF(right, line))
            font.setWeight(QFont.Weight.Normal)
            font.setPixelSize(14)
            p.setFont(font)
            p.setPen(ink)
            p.drawText(QRectF(right+4, line-13, 118, 26), Qt.AlignCenter, "15 分钟打卡线")


class StudyOverview(ScrollablePage):
    range_changed = Signal()
    details_requested = Signal()

    def __init__(self):
        super().__init__("", "")
        self.content_layout.setContentsMargins(16, 16, 16, 16)
        self.content_layout.setSpacing(14)
        self.data = None
        top = self._panel(3)
        heading = QHBoxLayout()
        self.caption = _label("本周概览", 24, 700)
        heading.addWidget(self.caption, 1)
        self.period = SegmentedControl([("本周", "week"), ("本月", "month"), ("全部", "all")])
        self.period.setObjectName("OverviewPeriod")
        self.period.set_value("week")
        self.period.value_changed.connect(lambda _: self.range_changed.emit())
        heading.addWidget(self.period)
        heading.addSpacing(14)
        self.details = QPushButton(navigation_icon("stats"), "查看明细  ›")
        self.details.setObjectName("CourseLink")
        self.details.setStyleSheet("font-size:16px;font-weight:600;")
        self.details.clicked.connect(self.details_requested.emit)
        heading.addWidget(self.details)
        top.addLayout(heading)
        metrics = QHBoxLayout()
        metrics.setSpacing(12)
        self.metrics = []
        for title, icon in (("学习时长", "clock"), ("时长打卡", "calendar"), ("任务全完成", "trophy")):
            card = QFrame()
            card.setObjectName("Card")
            row = QHBoxLayout(card)
            row.setContentsMargins(16, 10, 10, 10)
            column = QVBoxLayout()
            column.addWidget(_label(title, 17))
            value = _label("", 17, 600)
            column.addWidget(value)
            row.addLayout(column, 1)
            row.addWidget(_icon(icon, 72))
            metrics.addWidget(card, 1)
            self.metrics.append(value)
        top.addLayout(metrics, 1)
        middle = self._panel(4)
        title = QHBoxLayout()
        title.addWidget(_label("每日学习时长", 24, 700), 1)
        self.previous = QPushButton("‹")
        self.next = QPushButton("›")
        self.interval = QLabel()
        for button, direction in ((self.previous, -1), (self.next, 1)):
            button.clicked.connect(lambda checked=False, delta=direction: self._move(delta))
            button.setAccessibleName("前一段" if direction == -1 else "后一段")
        title.addWidget(self.previous)
        title.addWidget(self.interval)
        title.addWidget(self.next)
        title.addSpacing(10)
        unit = QLabel("单位：分钟")
        unit.setProperty("role", "subtitle")
        title.addWidget(unit)
        middle.addLayout(title)
        self.chart = DailyMinutes()
        middle.addWidget(self.chart, 1)
        bottom = self._panel(2)
        bottom.addWidget(_label("学习成果", 24, 700))
        results = QHBoxLayout()
        self.outcomes = []
        for name, icon, tip in (
            ("学完课时", "words", "完整学完一节计一次，包含复习"),
            ("复习单词", "cards", "按所选时段内已评分的智能复习词去重"),
            ("打字正确率", "target", "有效英文练习和有正确率记录的课程结算，按次平均"),
        ):
            if self.outcomes:
                rule = QFrame()
                rule.setFixedWidth(1)
                rule.setStyleSheet("background:rgba(122,164,142,80);")
                results.addWidget(rule)
            row = QHBoxLayout()
            row.addStretch()
            row.addWidget(_icon(icon, 54))
            row.addSpacing(10)
            column = QVBoxLayout()
            column.setSpacing(1)
            column.addStretch()
            column.addWidget(_label(name, 17))
            value = _label("", 21, 700)
            value.setToolTip(tip)
            column.addWidget(value)
            column.addStretch()
            self.outcomes.append(value)
            row.addLayout(column)
            row.addStretch()
            results.addLayout(row, 1)
        bottom.addLayout(results, 1)

    def _panel(self, stretch):
        panel = QFrame()
        panel.setObjectName("HomePanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 12, 16, 13)
        layout.setSpacing(10)
        self.content_layout.addWidget(panel, stretch)
        return layout

    def display(self, data):
        self.data = data
        period = self.period.value()
        self.caption.setText({"week": "本周概览", "month": "本月概览", "all": "全部概览"}[period])
        minutes = int(sum(data.seconds.values()) // 60)
        hours, minutes = divmod(minutes, 60)
        size = 38 if hours < 10 else 30 if hours < 100 else 23

        def big(number):
            return f'<span style="font-size:{size}px;font-weight:700">{number}</span>'

        self.metrics[0].setText((f"{big(hours)} 小时 " if hours else "") + f"{big(minutes)} 分钟")
        for label, amount in zip(self.metrics[1:], [data.checkins, data.task_days]):
            label.setText(f"{big(amount)} / {data.days} 天" if period != "all" else f"{big(amount)} 天")
        self.outcomes[0].setText(f"{big(data.lessons)} 节")
        self.outcomes[1].setText(f"{big(data.words)} 个")
        self.outcomes[2].setText(big(f"{data.accuracy:.1f}%") if data.accuracy is not None else "—")
        self._end = data.days
        self._move(0)

    def _move(self, delta):
        data = self.data
        self._end = min(data.days, max(1, self._end + 31 * delta))
        start = max(0, self._end - 31)
        self.chart.display(data, start, self._end - start, self.period.value() == "week")
        for widget in (self.previous, self.next, self.interval):
            widget.setVisible(data.days > 31)
        self.previous.setEnabled(start > 0)
        self.next.setEnabled(self._end < data.days)
        self.interval.setText(f"{self.chart.days[0][0]} 至 {self.chart.days[-1][0]}")
