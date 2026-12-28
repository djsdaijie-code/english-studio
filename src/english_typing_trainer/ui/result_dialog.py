from __future__ import annotations

from collections import Counter
from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from english_typing_trainer.services.practice_feedback import ResultChange
from english_typing_trainer.statistics.metrics import has_sufficient_speed_data, is_effective_result
from english_typing_trainer.typing_engine.session import SessionSnapshot, TypingSession


def _metric(title: str, value: str, change: float | None, unit: str) -> QFrame:
    card = QFrame()
    card.setObjectName("MetricCard")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 14, 16, 14)
    label = QLabel(title)
    label.setProperty("role", "metric-title")
    layout.addWidget(label)
    number = QLabel(value)
    number.setProperty("role", "metric-value")
    layout.addWidget(number)
    if change is not None:
        amount = round(change, 1)
        delta = QLabel(f"比上次 {amount:+.1f} {unit}" if amount else "与上次持平")
        delta.setProperty("role", "subtitle")
        layout.addWidget(delta)
    return card


class ResultDialog(QDialog):
    def __init__(
        self,
        session: TypingSession,
        snapshot: SessionSnapshot,
        *,
        has_next_section: bool,
        title: str = "练习完成",
        extra_lines: list[str] | None = None,
        allow_retry_errors: bool = False,
        retry_sentences: bool = True,
        allow_paragraph: bool = False,
        next_button_text: str = "继续下一段",
        change: ResultChange | None = None,
        review: QWidget | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.action = "library"
        self.setWindowTitle(title)
        self.setMinimumWidth(490)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        heading = QLabel(title)
        heading.setProperty("role", "page-title")
        layout.addWidget(heading)
        self.review = review
        if review is not None:
            layout.addWidget(review, 1)
            self.resize(850, min(650, self.screen().availableGeometry().height() - 50))

        chinese = session.speed_mode == "chinese"
        unit, speed = ("字/分钟", snapshot.cpm) if chinese else ("WPM", snapshot.wpm)
        sufficient = has_sufficient_speed_data(
            correct_characters=snapshot.speed_characters, active_seconds=snapshot.elapsed_active_seconds,
        )
        metrics = QHBoxLayout()
        metrics.setSpacing(12)
        metrics.addWidget(_metric(unit, f"{speed:.1f}" if sufficient else "—",
                                  change.speed if change else None, unit), 1)
        metrics.addWidget(_metric("准确率", f"{snapshot.accuracy:.1f}%",
                                  change.accuracy_points if change else None, "个百分点"), 1)
        layout.addLayout(metrics)
        if not sufficient:
            note = QLabel("有效输入不足 1 秒，暂不显示速度。" if snapshot.elapsed_active_seconds < 1
                          else "本次没有可计速的正确输入。")
            note.setProperty("role", "subtitle")
            layout.addWidget(note)

        self.details_button = QPushButton("查看详情")
        self.details_button.setProperty("variant", "ghost")
        self.details_button.setAutoDefault(False)
        self.details_button.setCheckable(True)
        self.details_button.toggled.connect(self._show_details)
        layout.addWidget(self.details_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.details = QScrollArea()
        self.details.setWidgetResizable(True)
        self.details.setFrameShape(QFrame.Shape.NoFrame)
        self.details.setFixedHeight(164)
        body = QWidget()
        detail_layout = QVBoxLayout(body)
        detail_layout.setContentsMargins(4, 0, 10, 0)
        lines = [
            f"有效打字时间  {snapshot.elapsed_active_seconds:.1f} 秒",
            f"暂停合计  {snapshot.paused_seconds:.1f} 秒",
            f"错误击键  {snapshot.error_keystrokes} 次",
            f"正确输入  {snapshot.correct_characters} 个字符",
            f"最长连续正确  {snapshot.best_streak} 个字符",
            f"正确汉字  {snapshot.speed_characters} 字" if chinese else
            (f"CPM  {snapshot.cpm:.1f}" if sufficient else "CPM  —"),
            *list(extra_lines or []),
        ]
        errors = Counter(error.target_char for error in session.errors)
        if errors:
            lines.append("常错字符  " + "、".join(f"{c!r} × {n}" for c, n in errors.most_common(5)))
        if sufficient and not is_effective_result(
            completed=snapshot.is_complete, correct_characters=snapshot.speed_characters,
            active_seconds=snapshot.elapsed_active_seconds,
        ):
            lines.append("本次样本较短，速度仅作参考。")
        lines.append("速度按正确汉字数计算。" if chinese else "WPM 按每 5 个正确字符折算为 1 个词。")
        lines.append("准确率包含退格修正前的错误击键。")
        for line in lines:
            label = QLabel(line)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            detail_layout.addWidget(label)
        self.details.setWidget(body)
        self.details.hide()
        layout.addWidget(self.details)

        primary = None
        if allow_paragraph:
            primary = self._button("整段跟打", "paragraph")
            layout.addWidget(primary)
        if allow_retry_errors and session.errors:
            label = "再练刚才打错的句子" if retry_sentences else "只重练本次出错内容"
            layout.addWidget(self._button(label, "retry_errors"))
        actions = QHBoxLayout()
        back = self._button("返回", "library")
        back.setProperty("variant", "ghost")
        actions.addWidget(back)
        actions.addStretch()
        restart = self._button("再练一次", "restart")
        actions.addWidget(restart)
        if has_next_section:
            next_button = self._button(next_button_text, "next")
            actions.addWidget(next_button)
            primary = primary or next_button
        layout.addLayout(actions)
        primary = primary or (back if review is not None else restart)
        primary.setProperty("variant", "primary")
        primary.setDefault(True)
        primary.setFocus()

    def _button(self, text: str, action: str) -> QPushButton:
        button = QPushButton(text)
        button.clicked.connect(partial(self._choose, action))
        return button

    def _show_details(self, expanded: bool) -> None:
        self.details_button.setText("收起详情" if expanded else "查看详情")
        self.details.setVisible(expanded)
        if self.review is None:
            self.adjustSize()

    def _choose(self, action: str) -> None:
        self.action = action
        self.accept()
