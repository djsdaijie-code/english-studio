from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox,
    QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from english_typing_trainer.models.vocabulary import PracticeSet
from english_typing_trainer.services.saved_sentences import SavedSentenceService


class SavedSentencesPage(QWidget):
    practice_requested = Signal(int)

    def __init__(self, service: SavedSentenceService | None) -> None:
        super().__init__()
        self.service = service
        self._sentences: list[PracticeSet] = []
        self._matches: list[PracticeSet] = []
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        listing = QVBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索原句或译文")
        self.search_input.setClearButtonEnabled(True)
        self.sentence_list = QListWidget()
        self.sentence_list.setAccessibleName("收藏句子")
        self.sentence_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sentence_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.sentence_list.setSpacing(3)
        self.sentence_list.setStyleSheet(
            "QListWidget::item { padding: 10px; border-radius: 6px; }"
            "QListWidget::item:selected { background: rgba(80, 130, 215, 0.22); }"
            "QListWidget::item:hover:!selected { background: rgba(80, 130, 215, 0.10); }"
        )
        listing.addWidget(self.search_input)
        listing.addWidget(self.sentence_list, stretch=1)
        layout.addLayout(listing, stretch=2)

        card = QFrame()
        card.setObjectName("Card")
        review = QVBoxLayout(card)
        review.setContentsMargins(20, 20, 20, 20)
        review.setSpacing(16)
        status_row = QHBoxLayout()
        self.status = QLabel()
        self.status.setProperty("role", "muted")
        self.status.setWordWrap(True)
        self.remove_button = QPushButton("取消收藏")
        self.remove_button.setProperty("variant", "ghost")
        status_row.addWidget(self.status, stretch=1)
        status_row.addWidget(self.remove_button)
        review.addLayout(status_row)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget { background: transparent; }")
        content = QWidget()
        detail = QVBoxLayout(content)
        detail.setContentsMargins(0, 12, 0, 12)
        detail.setSpacing(20)
        self.original = QLabel()
        self.original.setProperty("role", "page-title")
        self.translation = QLabel()
        self.translation.setObjectName("WordSourceSentence")
        for label in (self.original, self.translation):
            label.setWordWrap(True)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            detail.addWidget(label)
        detail.addStretch(1)
        self.scroll.setWidget(content)
        review.addWidget(self.scroll, stretch=1)

        actions = QHBoxLayout()
        self.previous_button = QPushButton("上一句")
        self.next_button = QPushButton("下一句")
        self.reveal_button = QPushButton("查看译文")
        self.reveal_button.setCheckable(True)
        self.practice_button = QPushButton("整句跟打")
        self.practice_button.setProperty("variant", "primary")
        actions.addWidget(self.previous_button)
        actions.addWidget(self.next_button)
        actions.addStretch(1)
        actions.addWidget(self.reveal_button)
        actions.addWidget(self.practice_button)
        review.addLayout(actions)
        layout.addWidget(card, stretch=3)

        self.search_input.textChanged.connect(self._filter)
        self.sentence_list.currentRowChanged.connect(self._show_current)
        self.sentence_list.itemActivated.connect(self._practice)
        self.previous_button.clicked.connect(lambda: self.sentence_list.setCurrentRow(self.sentence_list.currentRow() - 1))
        self.next_button.clicked.connect(lambda: self.sentence_list.setCurrentRow(self.sentence_list.currentRow() + 1))
        self.reveal_button.toggled.connect(self._reveal)
        self.practice_button.clicked.connect(self._practice)
        self.remove_button.clicked.connect(self._remove)
        self._show_current()

    def refresh(self) -> None:
        self._sentences = self.service.list_sentences() if self.service else []
        self._filter()

    def current_sentence(self) -> PracticeSet | None:
        row = self.sentence_list.currentRow()
        return self._matches[row] if 0 <= row < len(self._matches) else None

    def _filter(self) -> None:
        old = self.current_sentence()
        revealed = self.reveal_button.isChecked()
        query = self.search_input.text().strip().casefold()
        self._matches = [
            sentence for sentence in self._sentences
            if query in sentence.generated_text.casefold()
            or query in str(sentence.configuration.get("translation", "")).casefold()
        ]
        selected = next((i for i, s in enumerate(self._matches) if old and s.id == old.id), 0)
        with QSignalBlocker(self.sentence_list):
            self.sentence_list.clear()
            self.sentence_list.addItems([s.title for s in self._matches])
            self.sentence_list.setCurrentRow(selected)
        self._show_current()
        current = self.current_sentence()
        if revealed and old and current and old.id == current.id:
            self.reveal_button.setChecked(True)

    def _show_current(self) -> None:
        sentence = self.current_sentence()
        row = self.sentence_list.currentRow()
        count = len(self._matches)
        self.previous_button.setEnabled(row > 0)
        self.next_button.setEnabled(0 <= row < count - 1)
        self.scroll.verticalScrollBar().setValue(0)
        self.practice_button.setEnabled(bool(sentence))
        self.remove_button.setVisible(bool(sentence))
        self.reveal_button.setChecked(False)
        self.translation.hide()
        self.translation.setText(str(sentence.configuration.get("translation", "")) if sentence else "")
        self.reveal_button.setVisible(bool(self.translation.text()))
        if not sentence:
            self.status.setText("未找到匹配的句子" if self._sentences else "暂无收藏句子")
            self.original.setText("试试其他关键词。" if self._sentences else "在随手词典中收藏例句或整句，就能在这里复习。")
            return
        last = sentence.last_practiced_at
        progress = f"上次跟打 {last:%m-%d %H:%M}" if last else "尚未跟打"
        self.status.setText(f"第 {row + 1} / {count} 句    ·    {progress}")
        self.original.setText(sentence.generated_text)

    def _reveal(self, checked: bool) -> None:
        self.translation.setVisible(checked)
        self.reveal_button.setText("隐藏译文" if checked else "查看译文")

    def _practice(self) -> None:
        sentence = self.current_sentence()
        if sentence and sentence.id is not None:
            self.practice_requested.emit(sentence.id)

    def _remove(self) -> None:
        sentence = self.current_sentence()
        if not self.service or not sentence or sentence.id is None:
            return
        if QMessageBox.question(
            self, "取消收藏", "要取消收藏这句话吗？已有的练习记录会保留。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            self.service.remove(sentence.id)
            self.refresh()
