from PySide6.QtCore import Qt, Signal, QSignalBlocker, QSize
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from english_typing_trainer.ui.controls import ChoiceBox
from english_typing_trainer.ui.book_widgets import UndoBar, mastery_button
from english_typing_trainer.ui.segmented_control import SegmentedControl


class BookDrawer(QFrame):
    mastery = Signal(int, bool)
    preview = Signal(object)

    def __init__(self):
        super().__init__()
        self.setFixedWidth(282)
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 12, 10, 8)
        title = QLabel("单词本")
        title.setProperty("role", "section-title")
        layout.addWidget(title)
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
        self.list.setStyleSheet("QListWidget{padding:0;border:none} QListWidget::item:selected {background:rgba(0,168,107,0.17);}")
        self.list.itemClicked.connect(lambda it:self.preview.emit(it.data(Qt.UserRole)))
        self.list.itemActivated.connect(lambda it:self.preview.emit(it.data(Qt.UserRole)))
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
        self.list.clear()
        for row in rows:
            it = QListWidgetItem(self.list)
            it.setSizeHint(QSize(0, 60))
            it.setData(Qt.UserRole, row)
            group = QWidget()
            group.setStyleSheet("QWidget{background:transparent;}")
            line = QHBoxLayout(group)
            line.setContentsMargins(6, 3, 3, 3)
            label = QLabel()
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
            label.setTextFormat(Qt.PlainText)
            meaning = row["meaning_zh"] or "查看来源"
            label.setText("\n".join(label.fontMetrics().elidedText(t,Qt.ElideRight,136)
                                    for t in (row["display_word"],meaning)))
            label.setToolTip(row["display_word"] + "  " + meaning)
            line.addWidget(label, 1)
            line.addWidget(mastery_button(row,self.mastery))
            self.list.setItemWidget(it,group)
        self.list.verticalScrollBar().setValue(pos)
        self.message.setText(f"{len(rows)} 个词 · 掌握状态在各单词本同步" if rows else "这里暂时没有单词")
