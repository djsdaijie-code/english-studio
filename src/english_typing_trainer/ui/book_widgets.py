"""Small reusable controls for the learning book and the dictionary drawer."""
from html import escape

from PySide6.QtCore import Qt, Signal, QSignalBlocker, QTimer
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
    QSizePolicy, QStackedWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget,
)

from english_typing_trainer.ui.controls import ChoiceBox
from english_typing_trainer.ui.navigation_icons import navigation_icon


class UndoBar(QFrame):
    requested = Signal()

    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.undo = QPushButton("撤销")
        self.undo.setProperty("variant", "home-outline")
        self.undo.setFocusPolicy(Qt.NoFocus)
        self.undo.clicked.connect(self.requested.emit)
        layout.addWidget(self.label, 1)
        layout.addWidget(self.undo)
        self.timer = QTimer(self, singleShot=True, interval=6000)
        self.timer.timeout.connect(self.hide)
        self.hide()

    def offer(self, message):
        self.label.setText(message)
        self.show()
        self.timer.start()


class BookList(QFrame):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("Card")
        self.setFixedWidth(226)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 14, 10, 10)
        title = QLabel("我的单词本")
        title.setProperty("role", "section-title")
        layout.addWidget(title)
        self.list = QListWidget()
        self.list.setStyleSheet("QListWidget{border:none;padding:0;background:transparent}"
                                "QListWidget::item{padding:9px 4px;border-radius:6px;}"
                                "QListWidget::item:selected{background:#dff6e9;color:#0b6623;font-weight:bold;}")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(lambda _: self.changed.emit())
        layout.addWidget(self.list)
        self.signature = None

    def key(self):
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else "all"

    def select(self, key):
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == key:
                self.list.setCurrentRow(i)
                return

    def reload(self, catalog):
        sig = (list(catalog.books.items()), catalog.counts)
        if sig == self.signature:
            return
        self.signature = sig
        current = self.key()
        with QSignalBlocker(self.list):
            self.list.clear()
            for group, keys in [("", ["all", "daily"]),
                                ("课程单词本", [k for k in catalog.books if k.startswith("course:")]),
                                ("文章与其他", [k for k in catalog.books if k.startswith("article:") or k == "other"])]:
                if not keys:
                    continue
                if group:
                    heading = QListWidgetItem(group)
                    heading.setFlags(Qt.NoItemFlags)
                    self.list.addItem(heading)
                for k in keys:
                    title = catalog.books[k]
                    brief = self.list.fontMetrics().elidedText(title, Qt.ElideRight, 131)
                    item = QListWidgetItem(f"{brief}   {catalog.counts[k]}")
                    item.setIcon(navigation_icon("reading"))
                    item.setToolTip(title)
                    item.setData(Qt.UserRole, k)
                    self.list.addItem(item)
            self.select(current if current in catalog.books else "all")


def source_html(row, source):
    lines = []
    if row["forms"] and row["forms"] != [row["display_word"]]:
        lines.append("遇到过　" + escape(" · ".join(row["forms"])))
    if source.text:
        lines.append("<b>" + escape(source.text) + "</b>")
    if source.translation:
        lines.append(escape(source.translation))
    others = [name for key, name in row["books"].items() if key != source.book]
    if others:
        lines.append("也收录于　" + escape("、".join(others)))
    return "<br>".join(lines) or "暂无来源句"


class Sources(QFrame):
    visit = Signal(str, str)

    def __init__(self):
        super().__init__()
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        top = QHBoxLayout()
        self.word = QLabel()
        self.word.setTextFormat(Qt.PlainText)
        self.word.setProperty("role", "section-title")
        self.combo = ChoiceBox()
        self.combo.setSizeAdjustPolicy(ChoiceBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo.setMinimumContentsLength(3)
        self.combo.currentIndexChanged.connect(self.display)
        self.jump = QPushButton("回到原课")
        self.jump.setProperty("variant", "home-outline")
        self.jump.clicked.connect(self.go)
        top.addWidget(self.word)
        top.addWidget(self.combo, 1)
        top.addWidget(self.jump)
        layout.addLayout(top)
        self.text = QTextBrowser()
        self.text.setStyleSheet("QTextBrowser{border:0;padding:0;background:transparent;}")
        self.text.setFixedHeight(67)
        layout.addWidget(self.text)
        self.hide()

    def fill(self, row):
        self.setVisible(bool(row and row.get("selected_sources")))
        if not row or not row.get("selected_sources"):
            return
        self.row = row
        self.items = row["selected_sources"] + [s for s in row["sources"] if s not in row["selected_sources"]]
        with QSignalBlocker(self.combo):
            self.combo.clear()
            for source in self.items:
                gloss = " ".join(filter(None, (source.pos, source.meaning)))
                self.combo.addItem("  ·  ".join(filter(None, (source.label, source.form, gloss))))
        self.display(0)

    def display(self, idx):
        if idx < 0:
            return
        source = self.items[idx]
        self.word.setText(self.word.fontMetrics().elidedText(source.form, Qt.ElideRight, 158))
        self.combo.setToolTip(self.combo.itemText(idx))
        self.jump.setVisible(bool(source.course_id))
        self.text.setHtml(source_html(self.row, source))

    def go(self):
        s = self.items[self.combo.currentIndex()]
        self.visit.emit(s.course_id, s.lesson_id)


def mastery_button(row, signal):
    mastered = row["status"] == "mastered"
    button = QPushButton("重新加入" if mastered else "已掌握")
    button.setAccessibleName(button.text() + " " + row["display_word"])
    button.setToolTip("恢复所有单词本中的复习" if mastered else "在所有单词本中标记为已掌握")
    button.setProperty("variant", "home-outline")
    button.setStyleSheet("QPushButton{padding:2px 5px;min-height:24px;font-size:13px;}")
    button.setFocusPolicy(Qt.NoFocus)
    key = row["id"]
    if row.get("sense_count", 1) > 1:
        key = -row["selected_sense"].anchor
        button.setToolTip(f'同步所有单词本中的这个词义 · {row["meaning_zh"]}')
    button.clicked.connect(lambda: signal.emit(key, not mastered))
    return button


def sound_button():
    play = QToolButton()
    play.setIcon(navigation_icon("audio"))
    play.setAccessibleName("朗读")
    play.setFocusPolicy(Qt.NoFocus)
    play.setStyleSheet("QToolButton{border:0;padding:2px;background:transparent}")
    return play
