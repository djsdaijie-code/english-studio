from __future__ import annotations

import re
import sqlite3
from datetime import date
from pathlib import Path

from PySide6.QtCore import QEvent, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QTextCursor
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QSizePolicy, QVBoxLayout,
)

from english_typing_trainer.services.study_notebook import NotebookStore, Topic
from english_typing_trainer.ui.notebook_pdf import export_book


class RuledPaper(QPlainTextEdit):
    entered = Signal()
    leaving = Signal()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.entered.emit()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.leaving.emit()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        painter.setPen(QColor(114, 140, 105, 64))
        block = self.firstVisibleBlock()
        step = self.fontMetrics().lineSpacing()
        y = 0
        while block.isValid() and y < self.viewport().height():
            top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
            lines = block.layout()
            for i in range(lines.lineCount()):
                line = lines.lineAt(i)
                y = round(top + line.y() + line.height())
                painter.drawLine(0, y, self.viewport().width(), y)
            block = block.next()
        for pos in range(y + step, self.viewport().height(), step):
            painter.drawLine(0, pos, self.viewport().width(), pos)
        painter.end()


class StudyNotebook(QFrame):
    """One independent draft per lesson until the student chooses a different page."""

    def __init__(self, input_edit, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setMinimumWidth(315)
        self.input_edit = input_edit
        self.store = None
        self.topic = None
        self.pages = []
        self.index = 0
        self.dirty = False
        self.timer = QTimer(self, singleShot=True, interval=320)
        self.timer.timeout.connect(self.flush)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 14, 15, 12)
        layout.setSpacing(10)
        header = QHBoxLayout()
        title = QLabel("课程草稿本")
        title.setProperty("role", "section-title")
        header.addWidget(title)
        header.addStretch()
        self.status = QLabel("")
        self.status.setProperty("role", "subtitle")
        header.addWidget(self.status)
        layout.addLayout(header)
        row = QHBoxLayout()
        self.books = QComboBox()
        self.books.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.books.setMinimumContentsLength(3)
        self.books.setAccessibleName("选择草稿本")
        self.books.activated.connect(self._select_book)
        row.addWidget(self.books, 1)
        self.history = QPushButton("历史草稿")
        self.history.clicked.connect(self._history)
        row.addWidget(self.history)
        layout.addLayout(row)

        self.paper = QFrame()
        self.paper.setObjectName("Paper")
        sheet = QVBoxLayout(self.paper)
        sheet.setContentsMargins(14, 10, 10, 6)
        self.caption = QLabel()
        self.caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.caption.setTextFormat(Qt.PlainText)
        sheet.addWidget(self.caption)
        self.editor = RuledPaper()
        self.editor.setAccessibleName("草稿纸")
        self.editor.setPlaceholderText("在这里多打几遍生词，或记下自己的理解。")
        self.editor.setToolTip("Tab 切换输入区，Enter 换行。草稿不计入速度和准确率。")
        sheet.addWidget(self.editor)
        layout.addWidget(self.paper, 1)
        self._colors()
        nav = QHBoxLayout()
        nav.setSpacing(4)
        self.prev = QPushButton("‹")
        self.next = QPushButton("›")
        self.prev.setAccessibleName("上一页")
        self.next.setAccessibleName("下一页")
        self.number = QLabel()
        self.new = QPushButton("＋ 新一页")
        self.export = QPushButton("导出 PDF")
        for button in (self.prev, self.next, self.export, self.history):
            button.setProperty("variant", "ghost")
        for button in (self.prev, self.next, self.new, self.export):
            button.setStyleSheet("QPushButton {padding: 5px 8px; min-width: 14px;}")
        nav.addWidget(self.prev)
        nav.addWidget(self.number)
        nav.addWidget(self.next)
        nav.addStretch()
        nav.addWidget(self.export)
        nav.addWidget(self.new)
        layout.addLayout(nav)
        hint = QLabel("Tab 切换输入区  ·  草稿不计入打字成绩")
        hint.setProperty("role", "subtitle")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.prev.clicked.connect(lambda: self._go(self.index - 1))
        self.next.clicked.connect(lambda: self._go(self.index + 1))
        self.new.clicked.connect(self._new)
        self.export.clicked.connect(self._export)
        self.editor.textChanged.connect(self._changed)
        self.editor.leaving.connect(self.flush)
        input_edit.installEventFilter(self)
        self.editor.installEventFilter(self)

    def _colors(self):
        dark = self.palette().window().color().lightness() < 128
        paper, ink, border = ("#203128", "#ebfff2", "#415f50") if dark else ("#fffbf0", "#20392a", "#e2ded2")
        self.paper.setStyleSheet(f"""
            QFrame#Paper {{ background:{paper}; border:1px solid {border}; border-radius:9px; }}
            QFrame#Paper QLabel {{ color:{ink}; background:transparent; padding:3px; font-size:13px; }}
            QFrame#Paper QPlainTextEdit {{ color:{ink}; background:{paper}; border:0;
              border-left:2px solid #d99a86; border-radius:0; padding:2px 4px 2px 8px;
              font-family:'Consolas','Microsoft YaHei UI'; font-size:20px; }}
        """)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.PaletteChange and hasattr(self, "paper"):
            self._colors()

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.KeyPress and self.isVisible()
                and event.key() in (Qt.Key_Tab, Qt.Key_Backtab)
                and event.modifiers() in (Qt.NoModifier, Qt.ShiftModifier)):
            if not event.isAutoRepeat():
                target = self.input_edit if watched is self.editor else self.editor
                target.setFocus(Qt.OtherFocusReason)
            return True
        return super().eventFilter(watched, event)

    def open_topic(self, database, topic: Topic):
        if not self.flush():
            return False
        self.store = NotebookStore(database)
        self.topic = topic
        self._load(topic.book)
        return True

    def _load(self, book):
        titles = self.store.books()
        titles[self.topic.book] = self.topic.title
        self.books.clear()
        for key, title in titles.items():
            self.books.addItem(title, key)
        self.books.setCurrentIndex(self.books.findData(book))
        self.pages = self.store.pages(book)
        if book == self.topic.book:
            index = next((n for n in reversed(range(len(self.pages)))
                          if self.pages[n].topic.lesson == self.topic.lesson), len(self.pages))
        else:
            index = len(self.pages) - 1
        self._show_page(index)

    def _select_book(self, index):
        key = self.books.itemData(index)
        if self.flush():
            self._load(key)
        else:
            self.books.setCurrentIndex(self.books.findData(self._book))

    def _show_page(self, index):
        self.index = index
        page = self.pages[index] if index < len(self.pages) else None
        self._book = self.books.currentData()
        self.editor.blockSignals(True)
        self.editor.setPlainText(page.text if page else "")
        self.editor.moveCursor(QTextCursor.End)
        self.editor.blockSignals(False)
        self._update_header()

    def _update_header(self):
        page = self.pages[self.index] if self.index < len(self.pages) else None
        topic = page.topic if page else self.topic
        stamp = page.created[:10] if page else date.today().isoformat()
        self.caption.setText(f"{stamp}    {topic.subtitle}")
        self.caption.setToolTip(self.caption.text())
        self.books.setToolTip(topic.title)
        self.status.setText("已自动保存" if page else "自动保存")
        self.number.setText(f"第 {self.index + 1} 页")
        self.prev.setEnabled(self.index > 0)
        self.next.setEnabled(self.index + 1 < len(self.pages))
        self.export.setEnabled(bool(self.pages))
        self.history.setEnabled(bool(self.pages))
        self.new.setEnabled(page is not None and self._book == self.topic.book)

    def _changed(self):
        if self.store:
            self.dirty = True
            self.status.setText("保存中…")
            if not self.pages or self.index == len(self.pages):
                has_text = bool(self.editor.toPlainText().strip())
                self.new.setEnabled(has_text)
                self.history.setEnabled(has_text or bool(self.pages))
                self.export.setEnabled(has_text or bool(self.pages))
            self.timer.start()

    def flush(self):
        self.timer.stop()
        if not self.dirty:
            return True
        old = self.pages[self.index] if self.index < len(self.pages) else None
        text = self.editor.toPlainText()
        try:
            if old or text.strip():
                saved = self.store.save(old.topic if old else self.topic, old, text)
                if old and saved.id == old.id:
                    self.pages[self.index] = saved
                else:
                    self.pages = self.store.pages(saved.topic.book)
                    self.index = next(i for i, p in enumerate(self.pages) if p.id == saved.id)
        except (sqlite3.Error, OSError):
            self.status.setText("保存失败，请重试")
            return False
        self.dirty = False
        self._update_header()
        return True

    def _go(self, index):
        if self.flush() and 0 <= index < len(self.pages):
            self._show_page(index)
            self.editor.setFocus()

    def _new(self):
        if self.flush():
            self._show_page(len(self.pages))
            self.editor.setFocus()

    def _history(self):
        if not self.flush():
            return
        menu = QMenu(self)
        for number, page in reversed(list(enumerate(self.pages))):
            preview = " ".join(page.text.split())[:24].replace("&", "&&")
            title = page.topic.subtitle[:20].replace("&", "&&")
            action = menu.addAction(f"第 {number+1} 页   {page.updated[:10]}   {title}    {preview}")
            action.triggered.connect(lambda checked=False, i=number: self._go(i))
        menu.exec(self.history.mapToGlobal(self.history.rect().bottomLeft()))
        menu.deleteLater()

    def _export(self):
        if not self.flush():
            return
        title = self.books.currentText()
        name = re.sub(r'[<>:"/\\|?*]', "_", title)[:64]
        path, _ = QFileDialog.getSaveFileName(self, "导出整本草稿", name + " - 草稿本.pdf", "PDF (*.pdf)")
        if path:
            try:
                export_book(Path(path), title, self.store.pages(self._book))
                self.status.setText("已导出 PDF")
            except (OSError, ValueError, sqlite3.Error) as error:
                QMessageBox.warning(self, "导出失败", str(error))

    def hideEvent(self, event):
        self.flush()
        super().hideEvent(event)
