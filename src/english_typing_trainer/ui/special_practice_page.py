from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from english_typing_trainer.ui.controls import ChoiceBox
from english_typing_trainer.ui.scrollable_page import ScrollablePage
from english_typing_trainer.ui.navigation_icons import navigation_icon
from english_typing_trainer.ui.study_art import StudyArt
from english_typing_trainer.ui.theme import resource_root


class CollectionButton(QPushButton):
    def __init__(self, key, title):
        super().__init__()
        self.setObjectName("QuickDestination")
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumHeight(92)
        row = QHBoxLayout(self)
        row.setContentsMargins(18, 11, 16, 11)
        row.setSpacing(16)
        icon = QLabel()
        icon.setPixmap(QIcon(str(resource_root() / "icons" / f"hub-{key}.svg")).pixmap(54, 54))
        row.addWidget(icon)
        column = QVBoxLayout()
        column.setSpacing(3)
        name = QLabel(title)
        name.setStyleSheet("font-size:20px;font-weight:600;")
        self.count = QLabel()
        self.count.setProperty("role", "study-detail")
        column.addStretch()
        column.addWidget(name)
        column.addWidget(self.count)
        column.addStretch()
        row.addLayout(column, 1)
        arrow = QLabel()
        arrow.setPixmap(navigation_icon("chevron-right", "#8a9992").pixmap(20, 20))
        row.addWidget(arrow)
        for label in self.findChildren(QLabel):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAccessibleName(title)


class PracticeGeneratorDialog(QDialog):
    def __init__(self, mode: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mode = mode
        self.setWindowTitle("生成专项练习")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.range_combo = ChoiceBox()
        self.range_combo.addItem("最近 7 天", "7d")
        self.range_combo.addItem("最近 30 天", "30d")
        self.range_combo.addItem("最近 90 天", "90d")
        self.range_combo.addItem("全部", "all")
        self.count_combo = ChoiceBox()
        for label, value in (("5", 5), ("10", 10), ("20", 20), ("30", 30), ("50", 50)):
            self.count_combo.addItem(label, value)
        self.repeat_combo = ChoiceBox()
        for label, value in (("1", 1), ("3", 3), ("5", 5)):
            self.repeat_combo.addItem(label, value)
        self.arrangement_combo = ChoiceBox()
        self.arrangement_combo.addItem("重复排列", "repeat")
        self.arrangement_combo.addItem("轮转混合", "mixed")
        self.arrangement_combo.addItem("单词加原句", "with_context")
        form.addRow("时间范围", self.range_combo)
        form.addRow("数量", self.count_combo)
        if mode in {"error_words", "mixed_review"}:
            form.addRow("重复次数", self.repeat_combo)
            form.addRow("生成方式", self.arrangement_combo)
        layout.addLayout(form)

        button_row = QHBoxLayout()
        self.cancel_button = QPushButton("取消")
        self.confirm_button = QPushButton("生成预览")
        self.confirm_button.setProperty("variant", "primary")
        self.cancel_button.clicked.connect(self.reject)
        self.confirm_button.clicked.connect(self.accept)
        button_row.addStretch(1)
        button_row.addWidget(self.cancel_button)
        button_row.addWidget(self.confirm_button)
        layout.addLayout(button_row)

    def payload(self) -> dict[str, object]:
        return {
            "mode": self._mode,
            "range_key": self.range_combo.currentData(),
            "count": int(self.count_combo.currentData()),
            "repeat_count": int(self.repeat_combo.currentData()),
            "arrangement": self.arrangement_combo.currentData(),
        }


class SpecialPracticePage(ScrollablePage):
    generate_requested = Signal(dict)
    start_preview_requested = Signal()
    start_saved_requested = Signal(int)
    refresh_requested = Signal()
    start_today_review_requested = Signal()
    collection_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("", "", parent)
        self._dialogs: dict[str, PracticeGeneratorDialog] = {}
        layout = self.content_layout
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(16)
        self.summary_card = QFrame()
        self.summary_card.setObjectName("StudyReview")
        banner = QHBoxLayout(self.summary_card)
        banner.setContentsMargins(20, 9, 24, 9)
        banner.setSpacing(20)
        self.illustration = StudyArt("cards", 204, 137)
        banner.addWidget(self.illustration)
        info = QVBoxLayout()
        heading = QHBoxLayout()
        title = QLabel("今日复习")
        title.setStyleSheet("font-size:36px;font-weight:700;")
        heading.addWidget(title)
        self.scope = QLabel("全部单词本")
        self.scope.setObjectName("StudyPill")
        heading.addSpacing(10)
        heading.addWidget(self.scope, 0, Qt.AlignVCenter)
        heading.addStretch()
        info.addStretch()
        info.addLayout(heading)
        self.summary_label = QLabel()
        self.summary_label.setStyleSheet("font-size:18px;")
        self.summary_label.setWordWrap(True)
        info.addWidget(self.summary_label)
        info.addStretch()
        banner.addLayout(info, 1)
        self.today_review_button = QPushButton("开始复习  →")
        self.today_review_button.setObjectName("StudyStart")
        self.today_review_button.setStyleSheet(
            "font-size:21px;min-width:150px;min-height:54px;border-radius:13px;")
        banner.addWidget(self.today_review_button)
        layout.addWidget(self.summary_card, 3)

        collection = QLabel("我的收藏")
        collection.setProperty("role", "page-title")
        layout.addWidget(collection)
        self.collections = {}
        for key, title in (("words", "生词本"), ("sentences", "收藏句子"), ("notes", "学习笔记")):
            button = CollectionButton(key, title)
            button.clicked.connect(lambda checked=False, section=key: self.collection_requested.emit(section))
            self.collections[key] = button
        self.card_grid(list(self.collections.values()), 218, (3,), stretch=2)

        panel = QFrame()
        panel.setObjectName("HomePanel")
        practice = QVBoxLayout(panel)
        practice.setContentsMargins(18, 12, 18, 16)
        practice.setSpacing(8)
        heading = QHBoxLayout()
        title = QLabel("专项练习")
        title.setProperty("role", "page-title")
        heading.addWidget(title, 1)
        self.saved_button = QPushButton(navigation_icon("folder"), "已保存练习  ›")
        self.saved_button.setObjectName("CourseLink")
        self.saved_button.setStyleSheet("font-size:16px;")
        self.saved_button.setCheckable(True)
        heading.addWidget(self.saved_button)
        practice.addLayout(heading)
        grid = QFrame()
        grid.setObjectName("Card")
        rows = QVBoxLayout(grid)
        rows.setSpacing(0)
        rows.setContentsMargins(14, 2, 14, 2)
        self.entry_cards = {}
        self.examples = {}
        self.generators = {}
        for mode, text, icon, color in (
            ("error_words", "错词练习", "mistakes", "#ef9206"),
            ("error_characters", "易错按键", "typing", "#248edd"),
            ("context_sentences", "原句复习", "quote", "#14a044"),
        ):
            if self.generators:
                line = QFrame()
                line.setFixedHeight(1)
                line.setStyleSheet("background:rgba(124,159,140,65);")
                rows.addWidget(line)
            row = QHBoxLayout()
            row.setContentsMargins(6, 7, 4, 7)
            row.setSpacing(15)
            mark = QLabel()
            mark.setPixmap(navigation_icon(icon, color, 34).pixmap(34, 34))
            row.addWidget(mark)
            label = QLabel(text)
            label.setStyleSheet("font-size:19px;font-weight:600;")
            row.addWidget(label, 2)
            sample = QLabel()
            sample.setTextFormat(Qt.PlainText)
            sample.setProperty("role", "study-detail")
            sample.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            if mode == "error_characters":
                keys = QHBoxLayout()
                keys.setSpacing(10)
                self.keycaps = []
                keys.addWidget(sample)
                for _ in range(3):
                    cap = QLabel()
                    cap.setObjectName("Keycap")
                    cap.setAlignment(Qt.AlignCenter)
                    cap.setTextFormat(Qt.PlainText)
                    cap.hide()
                    self.keycaps.append(cap)
                    keys.addWidget(cap)
                keys.addStretch(1)
                row.addLayout(keys, 5)
            else:
                row.addWidget(sample, 5)
            self.examples[mode] = sample
            count = QLabel()
            count.setProperty("role", "study-detail")
            row.addWidget(count, 1)
            self.entry_cards[mode] = count
            start = QPushButton("开始")
            start.setMinimumWidth(82)
            start.setAccessibleName("开始" + text)
            start.setProperty("variant", "home-outline")
            start.clicked.connect(lambda checked=False, key=mode: self._open_generator(key))
            self.generators[mode] = start
            row.addWidget(start)
            rows.addLayout(row, 1)
        practice.addWidget(grid, 1)
        layout.addWidget(panel, 5)

        self.status_label = QLabel("")
        self.status_label.setProperty("role", "subtitle")
        self.status_label.setWordWrap(True)
        self.status_label.hide()

        preview_card = QFrame()
        preview_card.setObjectName("Card")
        preview_layout = QVBoxLayout(preview_card)
        preview_layout.setContentsMargins(16, 16, 16, 16)
        preview_title = QLabel("练习预览")
        preview_title.setProperty("role", "page-title")
        preview_title.setStyleSheet("font-size: 18px;")
        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMinimumHeight(150)
        self.preview.setPlaceholderText("选择一种专项练习后，再生成预览。")
        preview_heading = QHBoxLayout()
        self.start_preview_button = QPushButton("开始当前预览")
        preview_heading.addWidget(preview_title, stretch=1)
        preview_heading.addWidget(self.start_preview_button)
        preview_layout.addLayout(preview_heading)
        preview_layout.addWidget(self.status_label)
        preview_layout.addWidget(self.preview)

        saved_card = QFrame()
        saved_card.setObjectName("Card")
        saved_layout = QVBoxLayout(saved_card)
        saved_layout.setContentsMargins(16, 16, 16, 16)
        saved_title = QLabel("已保存练习")
        saved_title.setProperty("role", "page-title")
        saved_title.setStyleSheet("font-size: 18px;")
        self.saved_sets = QListWidget()
        self.saved_sets.setMinimumHeight(150)
        self.saved_sets.setSpacing(4)
        self.saved_sets.setWordWrap(True)
        self.saved_sets.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.start_saved_button = QPushButton("开始所选练习")
        self.refresh_button = QPushButton("刷新已保存练习")
        self.refresh_button.setProperty("variant", "ghost")
        saved_heading = QHBoxLayout()
        saved_heading.addWidget(saved_title, stretch=1)
        saved_heading.addWidget(self.start_saved_button)
        saved_layout.addLayout(saved_heading)
        saved_layout.addWidget(self.saved_sets)
        saved_layout.addWidget(self.refresh_button, alignment=Qt.AlignmentFlag.AlignRight)
        self.preview_card = preview_card
        self.saved_card = saved_card
        self.close_preview = QPushButton("收起")
        self.close_preview.setProperty("variant", "ghost")
        self.close_preview.clicked.connect(preview_card.hide)
        preview_heading.addWidget(self.close_preview)
        layout.addWidget(preview_card)
        layout.addWidget(saved_card)
        preview_card.hide()
        saved_card.hide()
        self.saved_button.toggled.connect(self._toggle_saved)
        self.saved_sets.currentRowChanged.connect(
            lambda _: self.start_saved_button.setEnabled(self.selected_saved_set_id() is not None))
        self.start_saved_button.setEnabled(False)

        self.start_preview_button.clicked.connect(self.start_preview_requested.emit)
        self.refresh_button.clicked.connect(self.refresh_requested.emit)
        self.today_review_button.clicked.connect(self.start_today_review_requested.emit)
        self.start_saved_button.clicked.connect(self._emit_start_saved)

    def _toggle_saved(self, opened):
        self.saved_card.setVisible(opened)
        if opened:
            self.refresh_requested.emit()
            QTimer.singleShot(0, self, lambda: self.ensureWidgetVisible(self.saved_card, 0, 8))

    def set_review_state(self, state):
        self.summary_label.setText(state.detail)
        self.today_review_button.setText(state.action + ("  →" if state.available else ""))
        self.today_review_button.setEnabled(bool(state.available))

    def set_counts(self, words, sentences, notes, choices):
        for key, value in (("words", f"{words} 个词"), ("sentences", f"{sentences} 句"), ("notes", f"{notes} 篇")):
            button = self.collections[key]
            button.count.setText(value)
            button.setAccessibleDescription(value)
        for key, unit in (("error_words", "个词"), ("error_characters", "个键"), ("context_sentences", "句")):
            count, names = choices[key]
            sample = "   ·   ".join(names)
            if key == "error_characters":
                self.examples[key].setVisible(not names)
                for i, cap in enumerate(self.keycaps):
                    cap.setText(names[i].upper() if i < len(names) and len(names[i]) == 1 else
                                names[i] if i < len(names) else "")
                    cap.setVisible(i < len(names))
            self.entry_cards[key].setText(f"{count} {unit}")
            self.entry_cards[key].setToolTip("最近 7 天，可在开始后更改范围")
            self.examples[key].setToolTip(sample or "可选择更长的练习范围")
            self.examples[key].setProperty("sample", sample or "最近 7 天暂无记录")
        QTimer.singleShot(0, self, self._fit_samples)

    def _fit_samples(self):
        for label in self.examples.values():
            label.setText(label.fontMetrics().elidedText(label.property("sample") or "", Qt.ElideRight, label.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.illustration.setVisible(self.width() >= 860)
        self.scope.setVisible(self.width() >= 650)
        QTimer.singleShot(0, self, self._fit_samples)

    def set_preview(self, text: str, message: str) -> None:
        self.preview_card.show()
        self.start_preview_button.setEnabled(bool(text))
        self.preview.setPlainText(text)
        self.status_label.setText(message)
        self.status_label.setVisible(bool(message))
        if self.isVisible() and (text or message):
            QTimer.singleShot(0, self, lambda: self.ensureWidgetVisible(self.start_preview_button, 0, 80))

    def populate_saved_sets(self, sets) -> None:
        previous = self.selected_saved_set_id()
        self.saved_sets.clear()
        for practice_set in sets:
            item = QListWidgetItem(
                f"{practice_set.title}\n{self._mode_label(practice_set.practice_mode)} · {practice_set.item_count} 项"
            )
            item.setData(Qt.ItemDataRole.UserRole, practice_set.id)
            self.saved_sets.addItem(item)
            if practice_set.id == previous:
                self.saved_sets.setCurrentItem(item)
        if sets and self.saved_sets.currentRow() < 0:
            self.saved_sets.setCurrentRow(0)
        if not sets:
            empty = QListWidgetItem("还没有保存的练习。生成预览后会自动保存。")
            empty.setFlags(Qt.NoItemFlags)
            self.saved_sets.addItem(empty)

    def selected_saved_set_id(self) -> int | None:
        item = self.saved_sets.currentItem()
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def generate_words(self):
        self._open_generator("vocabulary_review")

    def _open_generator(self, mode: str) -> None:
        dialog = self._dialogs.get(mode)
        if dialog is None:
            dialog = PracticeGeneratorDialog(mode, self)
            self._dialogs[mode] = dialog
        if dialog.exec():
            self.generate_requested.emit(dialog.payload())

    def _emit_start_saved(self) -> None:
        practice_set_id = self.selected_saved_set_id()
        if practice_set_id is not None:
            self.start_saved_requested.emit(practice_set_id)

    def _mode_label(self, practice_mode: str) -> str:
        mapping = {
            "error_words": "错词练习",
            "error_characters": "易错按键",
            "context_sentences": "原句复习",
            "vocabulary_review": "生词复习",
            "mixed_review": "混合复习",
        }
        return mapping.get(practice_mode, practice_mode)
