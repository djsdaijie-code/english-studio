from PySide6.QtCore import Qt, Signal, QSignalBlocker, QSize
from PySide6.QtWidgets import QFrame, QPushButton, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QToolButton, QVBoxLayout, QWidget

from english_typing_trainer.ui.controls import ChoiceBox
from english_typing_trainer.ui.book_widgets import UndoBar, mastery_button
from english_typing_trainer.ui.segmented_control import SegmentedControl


class BookRow(QWidget):
    def __init__(self, row, mastery, preview):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 4, 4, 4)
        layout.setSpacing(3)
        labels = QVBoxLayout()
        labels.setSpacing(0)
        for text, name in ((row["display_word"], "DrawerWord"), (row["meaning_zh"] or "查看来源", "DrawerGloss")):
            label = QLabel()
            label.setObjectName(name)
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
            label.setTextFormat(Qt.PlainText)
            label.setText(text)
            label.setMinimumWidth(0)
            label.setToolTip(text)
            labels.addWidget(label)
        layout.addLayout(labels, 1)
        if row["sense_count"] > 1:
            self.senses = QToolButton()
            self.senses.setText(f'{row["sense_count"]} 义')
            self.senses.setToolTip("查看各个词义")
            self.senses.setPopupMode(QToolButton.InstantPopup)
            menu = QMenu(self.senses)
            for sense in row["senses"]:
                source = next((s for s in row["selected_sources"] if sense.includes(s.context_id)), sense.sample)
                action = menu.addAction(f"{source.pos} {source.meaning or '待补义'}   ·   {sense.status}")
                action.setToolTip(source.text)
                selected = row | dict(selected_sources=[source], display_word=source.form,
                                      meaning_zh=source.meaning, selected_sense=sense)
                action.triggered.connect(lambda checked=False, item=selected: preview.emit(item))
            self.senses.setMenu(menu)
            layout.addWidget(self.senses)
        self.quick = mastery_button(row, mastery)
        layout.addWidget(self.quick)
        self.quick.hide()

    def enterEvent(self, event):
        self.quick.show()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.quick.hide()
        super().leaveEvent(event)


class BookDrawer(QFrame):
    mastery = Signal(int, bool)
    preview = Signal(object)

    def __init__(self):
        super().__init__()
        self.setFixedWidth(252)
        self.setObjectName("LookupDrawer")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 15)
        layout.setSpacing(12)
        title = QLabel("单词本")
        title.setObjectName("LookupTitle")
        bar = QHBoxLayout()
        bar.addWidget(title, 1)
        self.collapse = QPushButton("‹")
        self.collapse.setObjectName("LookupClose")
        self.collapse.setFixedWidth(30)
        self.collapse.setAccessibleName("收起单词本")
        bar.addWidget(self.collapse)
        layout.addLayout(bar)
        self.books = ChoiceBox()
        self.books.setSizeAdjustPolicy(ChoiceBox.AdjustToMinimumContentsLengthWithIcon)
        self.books.setAccessibleName("选择单词本")
        layout.addWidget(self.books)
        self.tabs = SegmentedControl([("学习中", "active"), ("已掌握", "mastered")])
        self.tabs.set_value("active")
        layout.addWidget(self.tabs)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索单词或词组")
        layout.addWidget(self.search)
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setObjectName("DrawerWords")
        self.list.currentItemChanged.connect(lambda it, _: self.preview.emit(it.data(Qt.UserRole)) if it else None)
        self.list.itemClicked.connect(lambda it: self.preview.emit(it.data(Qt.UserRole)))
        self.list.itemActivated.connect(lambda it: self.preview.emit(it.data(Qt.UserRole)))
        layout.addWidget(self.list, 1)
        self.message = QLabel()
        self.message.setProperty("role","subtitle")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.undo_bar = UndoBar()
        layout.addWidget(self.undo_bar)
        self.books.currentIndexChanged.connect(self.refresh)
        self.tabs.value_changed.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)
        self.catalog = None

    def sync(self, catalog, preferred=None):
        self.catalog = catalog
        key = preferred or self.books.currentData()
        with QSignalBlocker(self.books):
            self.books.clear()
            for k, name in catalog.books.items():
                self.books.addItem(name, k)
            self.books.setCurrentIndex(max(0, self.books.findData(key)))
        if preferred:
            self.tabs.set_value("active")
            self.search.clear()
        self.refresh()

    def refresh(self, *_):
        if not self.catalog or self.isHidden():
            return
        rows = self.catalog.rows(self.books.currentData(), status=self.tabs.value(), query=self.search.text())
        pos = self.list.verticalScrollBar().value()
        with QSignalBlocker(self.list):
            self.list.clear()
            for row in rows:
                it = QListWidgetItem(self.list)
                it.setSizeHint(QSize(0, 62))
                it.setData(Qt.UserRole, row)
                self.list.setItemWidget(it, BookRow(row, self.mastery, self.preview))
        self.list.verticalScrollBar().setValue(pos)
        self.message.setText(f"共 {len(rows)} 个词" if rows else "这里暂时没有单词")

    def select_root(self, root):
        with QSignalBlocker(self.list):
            for index in range(self.list.count()):
                item = self.list.item(index)
                if item.data(Qt.UserRole)["root"] == root:
                    self.list.setCurrentItem(item)
                    return
            self.list.setCurrentRow(-1)
