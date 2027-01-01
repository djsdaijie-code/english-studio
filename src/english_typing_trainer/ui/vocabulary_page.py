from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QTimer, QItemSelection, QItemSelectionModel, QModelIndex, QRect, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QHeaderView,
    QStyle,
    QStyleOptionButton,
)

from english_typing_trainer.ui.controls import ChoiceBox
from english_typing_trainer.database.manager import DatabaseManager
from english_typing_trainer.services.saved_sentences import SavedSentenceService
from english_typing_trainer.ui.saved_sentences import SavedSentencesPage
from english_typing_trainer.ui.segmented_control import SegmentedControl
from english_typing_trainer.ui.study_art import StudyArt
from english_typing_trainer.ui.navigation_icons import navigation_icon
from english_typing_trainer.ui.lesson_notes import NotesLibrary
from english_typing_trainer.ui.book_widgets import BookList, Sources, UndoBar, mastery_button, sound_button
from english_typing_trainer.ui.sense_panel import SensePanel


def _local_text(value: str | None) -> str:
    if not value:
        return "暂无"
    try:
        return datetime.fromisoformat(value).strftime("%m-%d %H:%M")
    except ValueError:
        return value


class SelectionRowHeader(QHeaderView):
    CHECKBOX_SIZE = 16

    def __init__(self, table: QTableWidget) -> None:
        super().__init__(Qt.Orientation.Vertical, table)
        self._table = table
        self.setDefaultAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setSectionsClickable(True)
        self.setMinimumWidth(58)
        self.setMaximumWidth(58)
        table.itemSelectionChanged.connect(self.viewport().update)

    def checkbox_rect_for_section(self, section: int) -> QRect:
        top = self.sectionViewportPosition(section)
        height = self.sectionSize(section)
        return QRect(6, top + (height - self.CHECKBOX_SIZE) // 2, self.CHECKBOX_SIZE, self.CHECKBOX_SIZE)

    def paintSection(self, painter, rect: QRect, logical_index: int) -> None:
        super().paintSection(painter, rect, logical_index)
        option = QStyleOptionButton()
        option.rect = QRect(
            rect.left() + 6,
            rect.top() + (rect.height() - self.CHECKBOX_SIZE) // 2,
            self.CHECKBOX_SIZE,
            self.CHECKBOX_SIZE,
        )
        option.state = QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Active
        selection_model = self._table.selectionModel()
        if selection_model and selection_model.isRowSelected(logical_index, QModelIndex()):
            option.state |= QStyle.StateFlag.State_On
        else:
            option.state |= QStyle.StateFlag.State_Off
        self.style().drawControl(QStyle.ControlElement.CE_CheckBox, option, painter, self)

    def mousePressEvent(self, event) -> None:
        position = event.position().toPoint()
        section = self.logicalIndexAt(position)
        if section >= 0 and self.checkbox_rect_for_section(section).contains(position):
            selection_model = self._table.selectionModel()
            if selection_model is not None:
                index = self._table.model().index(section, 0)
                command = (
                    QItemSelectionModel.SelectionFlag.Deselect
                    if selection_model.isRowSelected(section, QModelIndex())
                    else QItemSelectionModel.SelectionFlag.Select
                )
                selection_model.select(index, command | QItemSelectionModel.SelectionFlag.Rows)
                self._table.setFocus()
            event.accept()
            return
        super().mousePressEvent(event)


class VocabularyEditorDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("编辑生词")
        self.resize(520, 320)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.meaning_edit = QLineEdit()
        self.note_edit = QTextEdit()
        self.note_edit.setFixedHeight(120)
        form.addRow("中文释义", self.meaning_edit)
        form.addRow("备注", self.note_edit)
        layout.addLayout(form)
        buttons = QHBoxLayout()
        self.save_button = QPushButton("保存")
        self.save_button.setProperty("variant", "primary")
        self.cancel_button = QPushButton("取消")
        self.cancel_button.clicked.connect(self.reject)
        self.save_button.clicked.connect(self.accept)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)
        layout.addLayout(buttons)


class VocabularyPage(QWidget):
    refresh_requested = Signal()
    add_requested = Signal(str)
    refresh_gloss_requested = Signal(int)
    save_requested = Signal(int, str, str)
    archive_requested = Signal(int, bool)
    mastery_requested = Signal(int, bool)
    mastery_many_requested = Signal(object, bool)
    review_requested = Signal(int)
    open_learning_requested = Signal(int)
    play_requested = Signal(int)
    delete_requested = Signal(int)
    delete_many_requested = Signal(object)
    row_learning_requested = Signal(object)
    scope_changed = Signal(str)
    today_review_requested = Signal()
    sentence_practice_requested = Signal(int)

    def __init__(self, parent: QWidget | None = None, *, database: DatabaseManager | None = None) -> None:
        super().__init__(parent)
        self._rows: list[dict[str, object]] = []
        self._editor = VocabularyEditorDialog(self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 12)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("我的收藏")
        title.setProperty("role", "page-title")
        self.section_control = SegmentedControl([("生词本", "words"), ("收藏句子", "sentences"), ("学习笔记", "notes")])
        self.section_control.set_value("words")
        header.addWidget(title)
        header.addStretch(1)
        self.extra_review = QPushButton("加练生词")
        self.extra_review.setToolTip("按 FSRS 加练，包含今天新收藏的词")
        self.generate_words = QPushButton("生成生词练习")
        self.generate_words.setToolTip("生成可预览、可保存的生词跟打练习")
        header.addWidget(self.extra_review)
        header.addWidget(self.generate_words)
        header.addWidget(self.section_control)
        layout.addLayout(header)

        self.content_stack = QStackedWidget()
        words = QWidget()
        self.sentence_service = SavedSentenceService(database) if database else None
        self.sentences_page = SavedSentencesPage(self.sentence_service)
        self.sentences_page.practice_requested.connect(self.sentence_practice_requested.emit)
        self.content_stack.addWidget(words)
        self.content_stack.addWidget(self.sentences_page)
        self.notes_page = NotesLibrary(database)
        self.content_stack.addWidget(self.notes_page)
        layout.addWidget(self.content_stack, stretch=1)
        self.section_control.value_changed.connect(self.set_section)
        body = QVBoxLayout(words)
        body.setContentsMargins(0,0,0,0)
        body.setSpacing(12)
        self.banner = QFrame()
        self.banner.setObjectName("StudyReview")
        line = QHBoxLayout(self.banner)
        line.setContentsMargins(18,5,24,5)
        line.setSpacing(22)
        line.addWidget(StudyArt("cards",142,94))
        rule = QFrame()
        rule.setFixedSize(1, 66)
        rule.setStyleSheet("background:rgba(93,154,125,100)")
        line.addWidget(rule)
        info = QVBoxLayout()
        info.setSpacing(7)
        info.addStretch()
        caption = QHBoxLayout()
        today = QLabel("按范围复习")
        today.setStyleSheet("font-size:26px; font-weight:bold;")
        caption.addWidget(today)
        self.review_scope = ChoiceBox()
        self.review_scope.setObjectName("StudyScope")
        self.review_scope.setAccessibleName("今日复习范围")
        self.review_scope.addItem("全部单词本", "all")
        self.review_scope.addItem("当前列表", "filtered")
        caption.addWidget(self.review_scope)
        caption.addStretch()
        info.addLayout(caption)
        self.review_detail = QLabel()
        self.review_detail.setStyleSheet("font-size:18px;")
        info.addWidget(self.review_detail)
        info.addStretch()
        line.addLayout(info,1)
        self.today_review_button = QPushButton("开始复习  →")
        self.today_review_button.setObjectName("StudyStart")
        self.today_review_button.setMinimumWidth(166)
        line.addWidget(self.today_review_button)
        body.addWidget(self.banner)
        shell = QHBoxLayout()
        body.addLayout(shell,1)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(12)
        self.shelf = BookList()
        shell.addWidget(self.shelf)
        layout = QVBoxLayout()
        shell.addLayout(layout, 1)
        layout.setSpacing(8)
        self.shelf.changed.connect(self.switch_book)
        self.undo_bar = UndoBar()
        layout.addWidget(self.undo_bar)
        filter_card = QFrame()
        filter_card.setObjectName("Card")
        filter_layout = QVBoxLayout(filter_card)
        filter_layout.setContentsMargins(12, 9, 12, 10)
        heading = QHBoxLayout()
        self.book_title = QLabel("全部生词")
        self.book_title.setProperty("role", "section-title")
        self.book_title.setSizePolicy(self.book_title.sizePolicy().Policy.Ignored, self.book_title.sizePolicy().Policy.Preferred)
        self.book_title.setTextFormat(Qt.PlainText)
        heading.addWidget(self.book_title, 1)
        self.book_count = QLabel()
        self.book_count.setProperty("role", "subtitle")
        heading.addWidget(self.book_count)
        self.review_book = QPushButton("自由练习")
        self.review_book.setProperty("variant", "home-outline")
        self.review_book.clicked.connect(self.practice_book)
        heading.addWidget(self.review_book)
        filter_layout.addLayout(heading)
        top_filters = QHBoxLayout()
        self.scope_combo = ChoiceBox()
        self.scope_combo.addItem("待学习", "learning")
        self.scope_combo.addItem("已掌握", "mastered")
        self.scope_combo.addItem("全部状态", "all")
        self.scope_combo.addItem("当前文章已收藏", "article")
        self.lesson_combo = ChoiceBox()
        self.lesson_combo.setMinimumContentsLength(6)
        self.lesson_combo.setSizeAdjustPolicy(ChoiceBox.AdjustToMinimumContentsLengthWithIcon)
        self.lesson_combo.currentIndexChanged.connect(lambda _:self.refresh_requested.emit())
        self.search_input = QLineEdit()
        self.search_input.addAction(navigation_icon("search"), QLineEdit.LeadingPosition)
        self.search_input.setPlaceholderText("搜索单词、词组或释义")
        self.status_combo = ChoiceBox(self)
        self.status_combo.addItem("全部状态", "all")
        self.sort_combo = ChoiceBox()
        self.sort_combo.addItem("最近加入","first")
        self.sort_combo.addItem("出现次数","frequency")
        self.sort_combo.addItem("字母顺序","alpha")
        self.hide_mastered_checkbox = QCheckBox("隐藏已掌握", self)
        self.archived_checkbox = QCheckBox("显示已归档", self)
        self.due_only_checkbox = QCheckBox("只看待复习", self)
        self.refresh_button = QPushButton("刷新")
        self.refresh_button.setProperty("variant", "ghost")
        self.hide_mastered_checkbox.hide()
        self.status_combo.hide()
        top_filters.addWidget(self.search_input, 3)
        top_filters.addWidget(self.lesson_combo, 2)
        for widget in (self.scope_combo, self.sort_combo, self.refresh_button):
            top_filters.addWidget(widget)
        filter_layout.addLayout(top_filters)
        self.add_panel = QWidget()
        add_row = QHBoxLayout(self.add_panel)
        add_row.setContentsMargins(0,0,0,0)
        self.manual_word_input = QLineEdit()
        self.manual_word_input.addAction(navigation_icon("pen"), QLineEdit.LeadingPosition)
        self.manual_word_input.setPlaceholderText("随手记一个词或词组，按 Enter 加入日常生词")
        self.manual_word_input.returnPressed.connect(self._emit_add)
        self.add_button = QPushButton("加入日常生词")
        self.add_button.setProperty("variant", "home-outline")
        add_row.addWidget(self.manual_word_input)
        add_row.addWidget(self.add_button)
        filter_layout.addWidget(self.add_panel)
        layout.addWidget(filter_card)

        self.table = QTableWidget(0, 10)
        self.table.setMinimumHeight(98)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._gloss_menu)
        self.row_header = SelectionRowHeader(self.table)
        self.table.setVerticalHeader(self.row_header)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setHorizontalHeaderLabels(["单词", "出现次数", "音标", "中文意思", "词性", "来源", "状态", "最近练习", "发音", "操作"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for col in (1,2,6,7):
            self.table.setColumnHidden(col, True)
        for col, width in ((4,68),(8,60),(9,108)):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.Fixed)
            self.table.setColumnWidth(col, width)
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.setShowGrid(False)
        self.table.setStyleSheet("QTableWidget::item { padding: 3px 8px; border-bottom: 1px solid rgba(123,156,139,60); }")
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        layout.addWidget(self.table, stretch=1)
        self._expanded_word = None
        self.sense_panel = SensePanel()
        self.sense_panel.closed.connect(self._close_senses)
        layout.addWidget(self.sense_panel)
        self.sources = Sources()
        layout.addWidget(self.sources)

        footer = QHBoxLayout()
        self.empty_label = QLabel("暂无符合条件的生词")
        self.empty_label.setProperty("role", "muted")
        self.select_all_button = QPushButton("全选")
        self.select_all_button.setProperty("variant", "secondary")
        self.selected_count_label = QLabel("已选 0 项")
        self.selected_count_label.setProperty("role", "muted")
        self.edit_button = QPushButton("编辑释义")
        self.archive_button = QPushButton("归档")
        self.restore_button = QPushButton("恢复")
        self.mastered_button = QPushButton("标记掌握")
        self.learning_button = QPushButton("重新加入")
        self.review_button = QPushButton("立即复习")
        self.review_button.setProperty("variant", "primary")
        self.open_button = QPushButton("打开学习"); self.open_button.setProperty("variant", "primary")
        self.play_button = QPushButton("播放单词")
        self.delete_button = QPushButton("删除"); self.delete_button.setProperty("variant", "danger")
        footer.addWidget(self.empty_label)
        footer.addWidget(self.select_all_button)
        footer.addWidget(self.selected_count_label)
        footer.addStretch(1)
        self.show_source = QPushButton("查看来源")
        self.show_source.setCheckable(True)
        self.show_source.toggled.connect(self._update_action_state)
        footer.addWidget(self.show_source)
        footer.addWidget(self.edit_button)
        footer.addWidget(self.archive_button)
        footer.addWidget(self.restore_button)
        footer.addWidget(self.mastered_button)
        footer.addWidget(self.learning_button)
        footer.addWidget(self.play_button); footer.addWidget(self.delete_button); footer.addWidget(self.review_button); footer.addWidget(self.open_button)
        layout.addLayout(footer)

        self.status_label = QLabel("")
        self.status_label.setProperty("role", "subtitle")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.table.itemSelectionChanged.connect(self._update_action_state)
        self.select_all_button.clicked.connect(self._toggle_select_all)
        self.refresh_button.clicked.connect(self.refresh_requested.emit)
        self.today_review_button.clicked.connect(self.today_review_requested.emit)
        self.add_button.clicked.connect(self._emit_add)
        self.edit_button.clicked.connect(self._open_editor)
        self.archive_button.clicked.connect(lambda: self._emit_archive(True))
        self.restore_button.clicked.connect(lambda: self._emit_archive(False))
        self.mastered_button.clicked.connect(lambda: self._emit_mastery(True))
        self.learning_button.clicked.connect(lambda: self._emit_mastery(False))
        self.review_button.clicked.connect(self._emit_review)
        self.open_button.clicked.connect(self._emit_learning)
        self.play_button.clicked.connect(lambda: self._emit_id(self.play_requested))
        self.delete_button.clicked.connect(self._emit_delete)
        self.table.cellDoubleClicked.connect(lambda _row,_column:self._emit_learning())
        self.search_input.textChanged.connect(lambda _text:self.refresh_requested.emit())
        self.status_combo.currentIndexChanged.connect(lambda _index:self.refresh_requested.emit())
        self.scope_combo.currentIndexChanged.connect(lambda _index:self.scope_changed.emit(str(self.scope_combo.currentData())))
        self.sort_combo.currentIndexChanged.connect(lambda _index:self.refresh_requested.emit())
        self.hide_mastered_checkbox.toggled.connect(lambda _checked:self.refresh_requested.emit())
        self._update_action_state()
        for obsolete in (self.edit_button,self.archive_button,self.restore_button,self.review_button,self.archived_checkbox,self.due_only_checkbox):
            obsolete.hide()

    def switch_book(self):
        with QSignalBlocker(self.scope_combo), QSignalBlocker(self.search_input), QSignalBlocker(self.lesson_combo):
            self.scope_combo.setCurrentIndex(0)
            self.search_input.clear()
            self.lesson_combo.clear()
        self.refresh_requested.emit()

    def practice_book(self):
        first = next((r for r in self._rows if r["status"] != "mastered"), None)
        if first:
            self.open_learning_requested.emit(first["id"])

    def refresh_books(self, catalog, article):
        self.shelf.reload(catalog)
        scope = self.scope_combo.currentData()
        key = "article:" + str(article) if scope == "article" else self.shelf.key()
        self.book_title.setText(catalog.books.get(key, "当前文章"))
        self.book_title.setToolTip(self.book_title.text())
        self.add_panel.setVisible(key in ("daily", "all") and scope != "mastered")
        with QSignalBlocker(self.lesson_combo):
            selected = self.lesson_combo.currentData()
            options = catalog.lessons(key)
            self.lesson_combo.clear()
            self.lesson_combo.addItem("全部课时", "")
            for lesson, title in options:
                self.lesson_combo.addItem(title, lesson)
            self.lesson_combo.setCurrentIndex(max(0, self.lesson_combo.findData(selected)))
            self.lesson_combo.setVisible(bool(options))
        rows = catalog.rows(key, self.lesson_combo.currentData(),
                            {"learning":"active","mastered":"mastered"}.get(scope, "all"), self.search_input.text())
        if self.sort_combo.currentData() == "frequency":
            rows.sort(key=lambda r:-r["occurrence_count"])
        elif self.sort_combo.currentData() == "alpha":
            rows.sort(key=lambda r:r["root"])
        active = any(r["status"] != "mastered" for r in rows)
        self.review_book.setEnabled(active)
        self.book_count.setText(f"{len(rows)} 个词")
        self.populate_items(rows)
        self.set_status_message("")

    def set_review_state(self, state):
        self.review_detail.setText(state.detail)
        self.today_review_button.setEnabled(bool(state.available))
        self.today_review_button.setText(state.action + ("  →" if state.available else ""))

    def current_section(self) -> str:
        return self.section_control.value()

    def set_section(self, section: str) -> None:
        self.section_control.set_value(section)
        self.extra_review.setVisible(section == "words")
        self.generate_words.setVisible(section == "words")
        self.content_stack.setCurrentIndex({"sentences": 1, "notes": 2}.get(self.current_section(), 0))
        self.refresh_sentences()

    def show_words(self) -> None:
        self.set_section("words")

    def show_sentences(self) -> None:
        self.set_section("sentences")

    def refresh_sentences(self) -> None:
        if self.current_section() == "sentences":
            self.sentences_page.refresh()
        elif self.current_section() == "notes":
            self.notes_page.refresh()

    def save_sentence(self, text: str, translation: str = "") -> bool:
        if self.sentence_service is None:
            raise ValueError("生词本尚未连接数据库。")
        created = self.sentence_service.save(text, translation)
        self.refresh_sentences()
        return created

    def populate_items(self, rows: list[dict[str, object]]) -> None:
        current_id = self.selected_item_id()
        column = max(0, self.table.currentColumn())
        selected_ids = set(self.selected_item_ids())
        vertical = self.table.verticalScrollBar()
        horizontal = self.table.horizontalScrollBar()
        top, left = vertical.value(), horizontal.value()
        with QSignalBlocker(self.table):
            self._replace_rows(rows)
            current = next((i for i, row in enumerate(rows) if row["id"] == current_id), None)
            selected = [i for i, row in enumerate(rows) if row["id"] in selected_ids]
            flags = QItemSelectionModel.SelectionFlag
            if selected or (current is not None and not selected_ids):
                # Keep the keyboard cursor separate from checkbox selection.
                self.table.setCurrentCell(current if current is not None else selected[0], column, flags.NoUpdate)
                selection = QItemSelection()
                model = self.table.model()
                for index in selected:
                    item = model.index(index, 0)
                    selection.select(item, item)
                self.table.selectionModel().select(selection, flags.ClearAndSelect | flags.Rows)
                vertical.setValue(top)
                horizontal.setValue(left)
                if not self.table.isVisible():
                    QTimer.singleShot(0, self, lambda: vertical.setValue(top) if self._rows is rows else None)
            elif rows:
                self.table.setCurrentCell(0, 0, flags.ClearAndSelect | flags.Rows)
                self.table.scrollToTop()
        self.row_header.viewport().update()
        self._update_action_state()

    def _replace_rows(self, rows: list[dict[str, object]]) -> None:
        # Qt defers deleting index widgets. Hide them before replacing the model
        # so a rapid book switch cannot leave a clickable button over row one.
        for i in range(self.table.rowCount()):
            for column in (8, 9):
                old = self.table.cellWidget(i, column)
                if old:
                    old.hide()
        self._rows = rows
        self.table.setRowCount(len(rows))
        self.empty_label.setVisible(len(rows) == 0)
        for row_index, row in enumerate(rows):
            multi = row.get("sense_count", 1) > 1
            selected = {s.context_id for s in row.get("selected_sources", ())}
            senses = [s for s in row.get("senses", ()) if any(src.context_id in selected for src in s.sources)]
            summary = " · ".join(dict.fromkeys(s.sample.meaning for s in senses if s.sample.meaning))
            values = [
                row["display_word"],
                row.get("occurrence_count") or "-",
                row.get("phonetic") or "暂无",
                summary if len(senses) > 1 else row.get("meaning_zh") or row.get("meaning") or "待获取",
                " ".join(dict.fromkeys(s.sample.pos for s in senses)) if len(senses) > 1 else row.get("primary_part_of_speech") or "—",
                row.get("article_title") or "手动添加",
                self._status_label(str(row["status"])),
                _local_text(row.get("last_practiced_at") or row.get("last_reviewed_at") or None),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if column == 0:
                    item.setData(32, row["id"])
                    font = self.table.font()
                    font.setBold(True)
                    item.setFont(font)
                item.setToolTip(str(value))
                self.table.setItem(row_index, column, item)
            play = sound_button()
            play.clicked.connect(lambda checked=False, key=row["id"]: self.play_requested.emit(key))
            self.table.setCellWidget(row_index, 8, play)
            if multi:
                action = QPushButton(f'{row["sense_count"]} 个词义  ∨')
                action.setProperty("variant", "home-outline")
                action.setStyleSheet("QPushButton{padding:2px 5px;min-height:24px;font-size:13px;}")
                action.setToolTip("展开全部词义，分别管理掌握状态")
                action.clicked.connect(lambda checked=False, i=row_index: self._toggle_senses(i))
            else:
                action = mastery_button(row, self.mastery_requested)
            self.table.setCellWidget(row_index, 9, action)

    def _close_senses(self):
        self._expanded_word = None
        self.sense_panel.hide()

    def _toggle_senses(self, index):
        key = self._rows[index]["id"]
        if key == self._expanded_word and not self.sense_panel.isHidden():
            self._close_senses()
            return
        self.show_source.setChecked(False)
        self.table.selectRow(index)
        self._expanded_word = key
        self._update_action_state()
        self.table.scrollToItem(self.table.item(index, 0))

    def _gloss_menu(self, pos):
        index = self.table.indexAt(pos)
        if not index.isValid() or index.column() not in (0, 3):
            return
        row = self._rows[index.row()]
        sources = [s for s in row.get("selected_sources", ()) if s.context_id and s.text and " " not in s.form]
        if not sources:
            self.set_status_message("按原句重新获取释义需要有英文原句的单词。")
            return
        menu = QMenu(self)
        if len(sources) > 1:
            menu.addSection("重新获取释义 · 选择原句")
        menu.setToolTipsVisible(True)
        for source in sources:
            label = "重新获取释义" if len(sources) == 1 else self.fontMetrics().elidedText(source.text, Qt.ElideRight, 440)
            action = menu.addAction(label.replace("&", "&&"))
            action.setToolTip("仅将该词和这句英文发给 DeepSeek，可能产生费用。")
            action.triggered.connect(lambda checked=False, cid=source.context_id: self.refresh_gloss_requested.emit(cid))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.table.viewport().mapToGlobal(pos))

    def selected_item_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(32) if item else None

    def selected_item_ids(self) -> list[int]:
        selection_model = self.table.selectionModel()
        if selection_model is None:
            return []
        result: list[int] = []
        for index in sorted(selection_model.selectedRows(0), key=lambda item: item.row()):
            item = self.table.item(index.row(), 0)
            if item is not None and item.data(32) is not None:
                result.append(int(item.data(32)))
        return result

    def _selected_rows(self) -> list[dict[str, object]]:
        selection_model = self.table.selectionModel()
        if selection_model is None:
            return []
        indexes = sorted(selection_model.selectedRows(0), key=lambda item: item.row())
        return [self._rows[index.row()] for index in indexes if index.row() < len(self._rows)]

    def set_status_message(self, text: str) -> None:
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))

    def _selected_row(self) -> dict[str, object] | None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._rows):
            return None
        return self._rows[row]

    def _update_action_state(self) -> None:
        selected_rows = self._selected_rows()
        selected_count = len(selected_rows)
        has_selection = selected_count > 0
        single_selection = selected_count == 1
        self.show_source.setVisible(single_selection)
        expanded = self.show_source.isChecked()
        self.show_source.setText("收起来源" if expanded else "查看来源")
        self.sources.fill(selected_rows[0] if single_selection and expanded else None)
        if expanded:
            self._expanded_word = None
        current = selected_rows[0] if single_selection else None
        self.sense_panel.fill(current if current and current["id"] == self._expanded_word
                              and current.get("sense_count", 1) > 1 else None)
        self.selected_count_label.setText(f"已选 {selected_count} 项")
        all_selected = bool(self._rows) and selected_count == len(self._rows)
        self.select_all_button.setText("取消全选" if all_selected else "全选")
        self.select_all_button.setEnabled(bool(self._rows))
        self.edit_button.setEnabled(single_selection)
        self.review_button.setEnabled(single_selection)
        self.mastered_button.setEnabled(has_selection)
        self.learning_button.setEnabled(has_selection)
        self.open_button.setEnabled(single_selection)
        self.play_button.setEnabled(single_selection)
        self.open_button.setVisible(single_selection)
        self.play_button.setVisible(single_selection)
        self.delete_button.setEnabled(has_selection)
        has_unmastered = any(row.get("status") != "mastered" for row in selected_rows)
        has_mastered = any(row.get("status") == "mastered" for row in selected_rows)
        bulk = selected_count > 1 and all(r.get("sense_count", 1) == 1 for r in selected_rows)
        self.mastered_button.setVisible(has_unmastered and bulk)
        self.learning_button.setVisible(has_mastered and bulk)
        self.edit_button.hide(); self.archive_button.hide(); self.restore_button.hide(); self.review_button.hide()

    def _toggle_select_all(self) -> None:
        if self._rows and len(self.selected_item_ids()) < len(self._rows):
            self.table.selectAll()
        else:
            self.table.clearSelection()

    def _emit_add(self) -> None:
        if self.manual_word_input.text().strip():
            self.add_requested.emit(self.manual_word_input.text().strip())
            self.manual_word_input.clear()

    def _open_editor(self) -> None:
        item = self._selected_row()
        if item is None:
            return
        self._editor.meaning_edit.setText(str(item["meaning"]))
        self._editor.note_edit.setPlainText(str(item["note"]))
        if self._editor.exec():
            item_id = self.selected_item_id()
            if item_id is not None:
                self.save_requested.emit(
                    item_id,
                    self._editor.meaning_edit.text().strip(),
                    self._editor.note_edit.toPlainText().strip(),
                )

    def _emit_archive(self, archived: bool) -> None:
        item_id = self.selected_item_id()
        if item_id is not None:
            self.archive_requested.emit(item_id, archived)

    def _emit_mastery(self, mastered: bool) -> None:
        item_ids = self.selected_item_ids()
        if len(item_ids) == 1:
            self.mastery_requested.emit(item_ids[0], mastered)
        elif item_ids:
            self.mastery_many_requested.emit(item_ids, mastered)

    def _emit_review(self) -> None:
        item_id = self.selected_item_id()
        if item_id is not None:
            self.review_requested.emit(item_id)

    def _emit_id(self, signal) -> None:
        item_ids = self.selected_item_ids()
        if len(item_ids) == 1:
            signal.emit(item_ids[0])

    def _emit_delete(self) -> None:
        item_ids = self.selected_item_ids()
        if len(item_ids) == 1:
            self.delete_requested.emit(item_ids[0])
        elif item_ids:
            self.delete_many_requested.emit(item_ids)

    def _emit_learning(self) -> None:
        row=self._selected_row()
        if row:self.row_learning_requested.emit(row)

    def set_article_available(self,available:bool) -> None:
        index=self.scope_combo.findData("article")
        self.scope_combo.model().item(index).setEnabled(available)

    def _status_label(self, status: str) -> str:
        mapping = {
            "new": "新加入",
            "learning": "学习中",
            "reviewing": "复习中",
            "mastered": "已掌握",
        }
        return mapping.get(status, status)
