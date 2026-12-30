from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from english_typing_trainer.ui.study_art import StudyArt
from english_typing_trainer.models.learning import LearningDashboard
from english_typing_trainer.models.settings import DEFAULT_DAILY_GOAL_MINUTES
from english_typing_trainer.services.learning_progress import ACHIEVEMENT_NAMES
from english_typing_trainer.ui.today_learning_time import format_learning_duration


RANK_COLORS = {
    "启程": "#87a092",
    "微光": "#087453",
    "晨星": "#99edc3",
    "星河": "#98bf64",
    "极光": "#00a86b",
    "天穹": "#416f56",
    "恒星": "#aef359",
}


def _duration(total_seconds: int) -> str:
    minutes, seconds = divmod(total_seconds, 60)
    if not seconds:
        return f"{minutes} 分钟"
    return f"{minutes} 分 {seconds} 秒" if minutes else f"{seconds} 秒"


class ProgressRing(StudyArt):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("clock", 132, 114)
        self._progress = 0.0

    def get_progress(self) -> float:
        return self._progress

    def set_progress(self, value: float) -> None:
        self._progress = min(1.0, max(0.0, float(value)))
        self.update()

    progress = Property(float, get_progress, set_progress)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        super().paintEvent(event)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor("#55bb78"),3,Qt.SolidLine,Qt.RoundCap))
            p.drawLine(17,110,17+int(self._progress*98),110)


class DailyLearningCard(QFrame):

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("HomeGoalCard")
        self.setMinimumHeight(236)
        self.setMaximumHeight(252)
        self._played: set[int] = set()
        self._animation: QPropertyAnimation | None = None
        self._last_rank: str | None = None
        self._effects: list[tuple[QGraphicsOpacityEffect, QPropertyAnimation]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(17,12,17,10)
        root.setSpacing(6)
        header = QHBoxLayout()
        title = QLabel("时长打卡")
        title.setStyleSheet("font-size:22px;font-weight:bold;")
        self.checkin_label = QLabel()
        self.checkin_label.setObjectName("StudyPill")
        header.addWidget(title)
        header.addStretch()
        header.addWidget(self.checkin_label)
        root.addLayout(header)
        body = QHBoxLayout()
        self.ring = ProgressRing()
        body.addWidget(self.ring)
        separator = QFrame()
        separator.setFixedSize(1, 84)
        separator.setStyleSheet("background:rgba(93,154,125,90)")
        body.addWidget(separator)
        body.addSpacing(6)
        details = QVBoxLayout()
        details.setSpacing(3)
        self.time_label = self._detail_row("今日学习", format_learning_duration(0))
        self.goal_label = self._detail_row("学习目标", "0 分钟")
        self.streak_label = self._detail_row("连续打卡", "0 天")
        self.rank_value = self._detail_row("当前等级", "启程 III")
        self.minutes = QLabel()
        self.minutes.setObjectName("StudyMinutes")
        caption = QLabel("今日学习")
        caption.setStyleSheet("font-weight:600;font-size:16px;")
        details.addWidget(caption)
        details.addWidget(self.minutes)
        self.heading = QLabel()
        self.heading.setProperty("role", "home-meta")
        self.heading.setWordWrap(True)
        details.addWidget(self.heading)
        body.addLayout(details,1)
        root.addLayout(body,1)
        rule = QFrame()
        rule.setFixedHeight(1)
        rule.setStyleSheet("background:rgba(93,154,125,90)")
        root.addWidget(rule)
        footer = QHBoxLayout()
        self.month = self._detail_row("本月打卡","0 天")
        footer.addLayout(self.streak_label[0])
        for label in (self.streak_label[1], self.month[1]):
            label.setStyleSheet("font-size:19px;font-weight:bold;")
        footer.addSpacing(20)
        footer.addLayout(self.month[0])
        root.addLayout(footer)
        self.tier_label = QLabel()
        self.tier_label.setProperty("role", "home-meta")
        self.tier_label.setParent(self)
        self.tier_label.hide()

        # Retain the public fields used by the learning progression controller.
        self.total_label = QLabel()
        self.week_label = QLabel()
        self.rank_badge = QLabel("启程 III")
        self.xp_label = QLabel("累计经验 0")
        self.rank_progress = QProgressBar()
        self.rank_hint = QLabel()
        self.achievement_label = QLabel()

    @staticmethod
    def _detail_row(label: str, value: str) -> tuple[QHBoxLayout, QLabel]:
        row = QHBoxLayout()
        row.setContentsMargins(0, 6, 0, 6)
        name = QLabel(label)
        name.setProperty("role", "home-meta")
        value_label = QLabel(value)
        value_label.setProperty("role", "home-goal-value")
        row.addWidget(name)
        row.addStretch(1)
        row.addWidget(value_label)
        return row, value_label

    def update_dashboard(
        self,
        data: LearningDashboard,
        goal_minutes: int,
        *,
        animate: bool = False,
        reduce_motion: bool = False,
    ) -> None:
        goal_minutes = max(1, goal_minutes)
        goal_seconds = goal_minutes * 60
        elapsed = max(0, int(data.effective_seconds))
        target = min(1.0, elapsed / goal_seconds)
        if self._animation is not None:
            self._animation.stop()
        if animate and not reduce_motion:
            self._animate_ring(target)
        else:
            self.ring.set_progress(target)

        self.minutes.setText(f"{elapsed // 60} 分钟" if elapsed >= 60 else f"{elapsed} 秒")
        self.month[1].setText(f"{data.month_completed} 天")
        self.goal_label[1].setText(f"{goal_minutes} 分钟")
        self.time_label[1].setText(format_learning_duration(elapsed))
        self.streak_label[1].setText(f"{data.current_streak} 天")
        self.rank_value[1].setText(data.current_rank)
        self.checkin_label.setText("已自动打卡 · 满 15 分钟" if data.checked_in else "满 15 分钟自动打卡")
        if elapsed >= goal_seconds:
            self.heading.setText(f"已完成 {goal_minutes} 分钟学习目标")
        else:
            self.heading.setText(f"距 {goal_minutes} 分钟目标还差 {_duration(goal_seconds - elapsed)}")
        # A saved 15-minute goal stays in force. Show the half-hour reference
        # separately, without moving the check-in threshold or XP milestones.
        if goal_minutes < DEFAULT_DAILY_GOAL_MINUTES and elapsed < DEFAULT_DAILY_GOAL_MINUTES * 60:
            remaining = DEFAULT_DAILY_GOAL_MINUTES * 60 - elapsed
            self.tier_label.setText(f"学满 {DEFAULT_DAILY_GOAL_MINUTES} 分钟还需 {_duration(remaining)}")
        elif data.next_tier_minutes is None:
            self.tier_label.setText("今日经验已达最高档，继续学习仍会计时")
        else:
            self.tier_label.setText(f"下一经验档位 · {data.next_tier_minutes} 分钟")

        self.total_label.setText(f"累计有效打卡 {data.total_checkin_days} 天 · 本月 {data.month_completed} 天")
        self.week_label.setText(" ".join("●" if done else "○" for done in data.week_track))
        self.rank_badge.setText(data.current_rank)
        family = data.current_rank.split()[0]
        color = RANK_COLORS.get(family, "#87a092")
        self.rank_badge.setStyleSheet(f"padding: 8px 14px; border: 1px solid {color}; border-radius: 14px; font-weight: 650;")
        if self._last_rank is not None and self._last_rank != data.current_rank and not reduce_motion:
            self._fade_in(self.minutes, 1400)
        self._last_rank = data.current_rank
        self.xp_label.setText(f"累计经验 {data.total_xp}")
        self.rank_progress.setRange(0, max(1, data.rank_days_required))
        self.rank_progress.setValue(data.rank_days_current)
        self.rank_hint.setText("已达到最高等级" if data.next_rank is None else f"距离 {data.next_rank} 还差 {max(0, data.rank_days_required - data.rank_days_current)} 天")
        achievement = ACHIEVEMENT_NAMES.get(data.latest_achievement, data.latest_achievement)
        self.achievement_label.setText(f"最近成就：{achievement}")
        self.minutes.setToolTip(self.time_label[1].text())
        self.setToolTip(f"{data.current_rank} · {self.total_label.text()}\n{self.tier_label.text()}\n"
                        f"{self.xp_label.text()} · {self.rank_hint.text()}\n{self.achievement_label.text()}")

    def play_milestone(self, minutes: int, reduce_motion: bool = False) -> bool:
        if minutes in self._played:
            return False
        self._played.add(minutes)
        if not reduce_motion:
            self._animate_ring(self.ring.progress)
        return True

    def play_achievement(self, name: str, reduce_motion: bool = False) -> None:
        self.achievement_label.setText(f"最近成就：{name}")
        if not reduce_motion:
            self._fade_in(self.minutes, 650)

    def _fade_in(self, widget: QWidget, duration: int) -> None:
        effect = QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(duration)
        animation.setStartValue(0.15)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(
            lambda: self._effects.remove((effect, animation)) if (effect, animation) in self._effects else None
        )
        self._effects.append((effect, animation))
        animation.start()

    def _animate_ring(self, target: float) -> None:
        animation = QPropertyAnimation(self.ring, b"progress", self)
        animation.setDuration(750)
        animation.setStartValue(self.ring.progress)
        animation.setEndValue(target)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.start()
        self._animation = animation
