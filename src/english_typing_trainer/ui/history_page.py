from __future__ import annotations

from datetime import date, datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QHeaderView,
)

from english_typing_trainer.ui.controls import CalendarField, ChoiceBox


PRACTICE_TYPE_LABELS = {
    "article": "普通文章",
    "article_section": "普通文章",
    "chinese_article": "中文五笔",
    "error_words": "错词练习",
    "error_characters": "错误字符",
    "context_sentences": "原句复习",
    "vocabulary_review": "生词复习",
    "mixed_review": "混合复习",
    "saved_sentence": "收藏句子",
    "saved_sentence_chinese": "收藏句子",
}
CHINESE_PRACTICE_TYPES = {"chinese_article", "saved_sentence_chinese"}


def practice_type_label(practice_type: str) -> str:
    return PRACTICE_TYPE_LABELS.get(practice_type, practice_type)


def _local_text(value: str | None) -> str:
    if not value:
        return "暂无"
    try:
        return datetime.fromisoformat(value).strftime("%Y年%m月%d日 %H:%M")
    except ValueError:
        return value


class HistoryPage(QWidget):
    view_detail_requested = Signal(int)
    delete_session_requested = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        title = QLabel("练习记录")
        title.setProperty("role", "page-title")
        subtitle = QLabel("查看每次练习的时间、成绩和详细错误。")
        subtitle.setProperty("role", "subtitle")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        filter_card = QFrame()
        filter_card.setObjectName("Card")
        filters = QVBoxLayout(filter_card)
        filters.setContentsMargins(16, 16, 16, 16)
        filters.setSpacing(10)

        self.article_filter = ChoiceBox()
        self.article_filter.addItem("全部文章", None)
        self.range_filter = ChoiceBox()
        self.range_filter.addItem("全部时间", "all")
        self.range_filter.addItem("今天", "today")
        self.range_filter.addItem("最近 7 天", "7d")
        self.range_filter.addItem("最近 30 天", "30d")
        self.range_filter.addItem("自定义", "custom")
        self.start_date = CalendarField()
        self.start_date.setCalendarPopup(True)
        self.start_date.setDate(date.today())
        self.end_date = CalendarField()
        self.end_date.setCalendarPopup(True)
        self.end_date.setDate(date.today())
        self.completed_filter = ChoiceBox()
        self.completed_filter.addItem("全部状态", None)
        self.completed_filter.addItem("仅已完成", True)
        self.completed_filter.addItem("仅未完成", False)
        self.practice_type_filter = ChoiceBox()
        self.practice_type_filter.addItem("全部练习", None)
        for mode, label in PRACTICE_TYPE_LABELS.items():
            # Language variants share their parent filter.
            if mode != "article_section" and mode not in CHINESE_PRACTICE_TYPES:
                self.practice_type_filter.addItem(label, mode)
        self.sort_filter = ChoiceBox()
        self.sort_filter.addItem("按时间", "created_at")
        self.sort_filter.addItem("按 WPM", "wpm")
        self.sort_filter.addItem("按正确率", "accuracy")
        self.sort_filter.addItem("按错误数", "error_keystrokes")
        self.sort_filter.addItem("按时长", "active_seconds")
        self.desc_checkbox = QCheckBox("倒序")
        self.desc_checkbox.setChecked(True)
        self.valid_only_checkbox = QCheckBox("只看有效成绩")
        self.refresh_button = QPushButton("刷新")
        self.refresh_button.setProperty("variant", "primary")

        self.article_filter.setSizeAdjustPolicy(ChoiceBox.AdjustToMinimumContentsLengthWithIcon)
        self.article_filter.setMinimumContentsLength(6)
        source_row = QHBoxLayout()
        source_row.addWidget(self.article_filter, 1)
        source_row.addWidget(self.range_filter)
        source_row.addWidget(self.start_date)
        source_row.addWidget(QLabel("至"))
        source_row.addWidget(self.end_date)
        filters.addLayout(source_row)
        result_row = QHBoxLayout()
        for widget in (self.completed_filter, self.practice_type_filter, self.sort_filter,
                       self.desc_checkbox, self.valid_only_checkbox):
            result_row.addWidget(widget)
        result_row.addStretch(1)
        result_row.addWidget(self.refresh_button)
        filters.addLayout(result_row)
        layout.addWidget(filter_card)

        self.table = QTableWidget(0, 10)
        self.table.setAlternatingRowColors(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setHorizontalHeaderLabels(
            ["时间", "练习类型", "文章 / 练习", "段落", "状态", "时长", "速度", "CPM", "正确率", "错误数"]
        )
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, stretch=1)

        footer = QHBoxLayout()
        self.empty_label = QLabel("暂无练习记录")
        self.empty_label.setProperty("role", "muted")
        self.detail_button = QPushButton("查看详情")
        self.delete_button = QPushButton("删除记录")
        self.delete_button.setProperty("variant", "danger")
        self.detail_button.setEnabled(False)
        self.delete_button.setEnabled(False)
        footer.addWidget(self.empty_label)
        footer.addStretch(1)
        footer.addWidget(self.detail_button)
        footer.addWidget(self.delete_button)
        footer.addSpacing(56)
        layout.addLayout(footer)

        self.table.itemSelectionChanged.connect(self._update_action_state)
        self.detail_button.clicked.connect(self._emit_detail)
        self.delete_button.clicked.connect(self._emit_delete)

    def populate_articles(self, articles) -> None:
        current = self.article_filter.currentData()
        self.article_filter.blockSignals(True)
        self.article_filter.clear()
        self.article_filter.addItem("全部文章", None)
        for article in articles:
            self.article_filter.addItem(article.title, article.id)
        index = self.article_filter.findData(current)
        self.article_filter.setCurrentIndex(index if index >= 0 else 0)
        self.article_filter.blockSignals(False)

    def populate_history(self, rows) -> None:
        self.table.setRowCount(len(rows))
        self.empty_label.setVisible(len(rows) == 0)
        for row_index, row in enumerate(rows):
            is_effective = bool(row["is_effective_result"])
            chinese_typing = row["practice_type"] in CHINESE_PRACTICE_TYPES
            speed_text = (
                f"{row['cpm']:.1f} 字/分"
                if chinese_typing and is_effective
                else (f"{row['wpm']:.1f} WPM" if is_effective else "数据不足")
            )
            values = [
                _local_text(row["created_at"]),
                practice_type_label(row["practice_type"]),
                row["article_title"] or row["practice_set_title"] or "已删除内容",
                str((row["section_index"] or 0) + 1) if row["section_index"] is not None else "-",
                "已完成" if row["completed"] else "未完成",
                f"{row['active_seconds']:.1f} 秒",
                speed_text,
                "-" if chinese_typing else (f"{row['cpm']:.1f}" if is_effective else "数据不足"),
                f"{row['accuracy']:.1f}%" if is_effective else "数据不足",
                str(row["error_keystrokes"]),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if column == 4:
                    item.setData(Qt.ItemDataRole.UserRole, row["id"])
                self.table.setItem(row_index, column, item)
        self._update_action_state()

    def selected_session_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 4)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _update_action_state(self) -> None:
        has_selection = self.selected_session_id() is not None
        self.detail_button.setEnabled(has_selection)
        self.delete_button.setEnabled(has_selection)

    def _emit_detail(self) -> None:
        session_id = self.selected_session_id()
        if session_id is not None:
            self.view_detail_requested.emit(session_id)

    def _emit_delete(self) -> None:
        session_id = self.selected_session_id()
        if session_id is not None:
            self.delete_session_requested.emit(session_id)
