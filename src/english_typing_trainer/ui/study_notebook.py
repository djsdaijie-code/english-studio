from __future__ import annotations

import re
import sqlite3
from dataclasses import replace
from datetime import date
from pathlib import Path

from PySide6.QtCore import QEvent, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QTextCursor
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QLabel, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QSizePolicy, QVBoxLayout,
)

from english_typing_trainer.ui.controls import ChoiceBox
from english_typing_trainer.services.study_notebook import CourseDraftStore, NotebookStore, Topic
from english_typing_trainer.ui.navigation_icons import navigation_icon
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
    """Continuous course days and the existing paged article notebooks."""

    def __init__(self, input_edit, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setMinimumWidth(315)
        self.input_edit = input_edit
        self.repository = None
        self._course = self._switching = self._restore_pending = self._position_dirty = False
        self._written_icon = navigation_icon("words")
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
        self.header_icon = QLabel()
        self.header_icon.setPixmap(navigation_icon("article").pixmap(19, 19))
        header.addWidget(self.header_icon)
        header.addWidget(title)
        header.addStretch()
        self.saved_icon = QLabel()
        self.saved_icon.setPixmap(navigation_icon("check").pixmap(16, 16))
        self.saved_icon.hide()
        header.addWidget(self.saved_icon)
        self.status = QLabel("")
        self.status.setProperty("role", "subtitle")
        header.addWidget(self.status)
        layout.addLayout(header)
        row = QHBoxLayout()
        self.books = ChoiceBox()
        self.books.setSizeAdjustPolicy(ChoiceBox.AdjustToMinimumContentsLengthWithIcon)
        self.books.setMinimumContentsLength(3)
        self.books.setAccessibleName("选择草稿本")
        self.books.activated.connect(self._select_book)
        row.addWidget(self.books, 1)
        self.history = QPushButton("历史草稿")
        self.history.clicked.connect(self._history)
        row.addWidget(self.history)
        layout.addLayout(row)

        day_row = QHBoxLayout()
        self.days = ChoiceBox()
        self.days.setSizeAdjustPolicy(ChoiceBox.AdjustToMinimumContentsLengthWithIcon)
        self.days.setMinimumContentsLength(3)
        self.days.setAccessibleName("选择课程学习日")
        self.days.activated.connect(self._select_day)
        day_row.addWidget(self.days, 1)
        self.back_today = QPushButton("返回当前学习日")
        self.back_today.setIcon(navigation_icon("return"))
        self.back_today.setProperty("variant", "home-outline")
        self.back_today.setStyleSheet("padding: 3px 7px; min-height: 25px;")
        self.back_today.clicked.connect(self._return_today)
        self.days.hide()
        self.back_today.hide()
        day_row.addWidget(self.back_today)
        layout.addLayout(day_row)

        self.paper = QFrame()
        self.paper.setObjectName("Paper")
        sheet = QVBoxLayout(self.paper)
        sheet.setContentsMargins(14, 10, 10, 6)
        self.caption = QLabel()
        self.caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.caption.setTextFormat(Qt.PlainText)
        self.sheet = sheet
        sheet.addWidget(self.caption)
        self.editor = RuledPaper()
        self.editor.setAccessibleName("草稿纸")
        self.editor.setPlaceholderText("在这里多打几遍生词，或记下自己的理解。")
        self.editor.setToolTip("Tab 切换输入区，Enter 换行。草稿不计入速度和准确率。")
        sheet.addWidget(self.editor)
        layout.addWidget(self.paper, 1)
        self._colors()
        nav = QHBoxLayout()
        self.nav = nav
        nav.setSpacing(4)
        self.prev = QPushButton("‹")
        self.next = QPushButton("›")
        self.prev.setAccessibleName("上一页")
        self.next.setAccessibleName("下一页")
        self.number = QLabel()
        self.new = QPushButton("＋ 新一页")
        self.export = QPushButton("导出 PDF")
        self.export.setIcon(navigation_icon("export"))
        self.export_menu = QMenu(self.export)
        self.export_day = self.export_menu.addAction(navigation_icon("article"), "导出当天草稿")
        self.export_day.triggered.connect(lambda: self._export_days(True))
        self.export_course = self.export_menu.addAction(navigation_icon("reading"), "导出整门课程草稿")
        self.export_course.triggered.connect(lambda: self._export_days(False))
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
        self.editor.cursorPositionChanged.connect(self._position_changed)
        self.editor.verticalScrollBar().valueChanged.connect(self._position_changed)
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
        self._course = topic.book.startswith("course:")
        self._restore_pending = False
        self.topic = topic
        self.saved_icon.hide()
        self.days.setVisible(self._course)
        self.back_today.hide()
        for control in (self.new, self.prev, self.next, self.number, self.history):
            control.setVisible(not self._course)
        self.books.setEnabled(True)
        self.days.setEnabled(True)
        self.editor.setEnabled(True)
        self.export.setMenu(self.export_menu if self._course else None)
        self.export.setStyleSheet("padding: 4px 20px 4px 8px; min-height: 24px; border:1px solid #67a87a;"
                                  if self._course else "")
        if self._course:
            self.sheet.removeWidget(self.caption)
            self.nav.insertWidget(0, self.caption, 1)
            self.caption.setProperty("role", "subtitle")
            self.pages = []
            return self._open_course(database)
        self.nav.removeWidget(self.caption)
        self.sheet.insertWidget(0, self.caption)
        self.store = NotebookStore(database)
        self._load(topic.book)
        return True

    def _open_course(self, database):
        self.store = CourseDraftStore(database)
        self.draft = None
        self._switching = True
        self.editor.clear()
        self.days.clear()
        self.books.clear()
        self._switching = False
        self._position_dirty = False
        self._catalog = {}
        try:
            self.store.prepare()
            if self.repository:
                for course in self.repository.list_courses():
                    book = "course:" + course.stable_key
                    self._catalog[book] = (course.title, {
                        lesson.stable_key: lesson.title
                        for level in course.levels for unit in level.units for lesson in unit.lessons
                    })
            titles = self.store.books()
            titles[self.topic.book] = self.topic.title
            for key, title in titles.items():
                self.books.addItem(self._catalog[key][0] if key in self._catalog else title, key)
            self._load_days(self.topic.book, self.topic.lesson)
        except (sqlite3.Error, OSError, RuntimeError):
            self.store = None
            self.status.setText("草稿暂不可用，请重新进入")
            self.caption.clear()
            self.back_today.hide()
            self.export.setEnabled(False)
            self.editor.setEnabled(False)
            self.books.setEnabled(False)
            self.days.setEnabled(False)
            return False
        return True

    def _load_days(self, book, lesson=None):
        self.books.setCurrentIndex(self.books.findData(book))
        written = self.store.outline(book)
        self._titles = dict(self._catalog.get(book, ("", {}))[1])
        # An unavailable course can lose its final non-empty draft while the
        # selector is open. Never leave another course's text in the editor.
        if not self._titles and not written and book != self.topic.book:
            self._load_days(self.topic.book, self.topic.lesson)
            return
        for key, title in written.items():
            self._titles.setdefault(key, title)
        if book == self.topic.book:
            self._titles[self.topic.lesson] = self.topic.subtitle
            lesson = lesson or self.topic.lesson
        self.days.clear()
        self._labels = {}
        for i, (key, title) in enumerate(self._titles.items(), 1):
            label = f"Day {i:02d} · {title}"
            self._labels[key] = label
            self.days.addItem(self._written_icon if key in written else QIcon(), label, key)
            self.days.setItemData(i - 1, label, Qt.ToolTipRole)
        if lesson is None:
            lesson = next(reversed(written), next(iter(self._titles), None))
        if lesson is not None:
            self._display_day(lesson)

    def _display_day(self, lesson):
        # topic always tracks the practice. Browsing never redirects course
        # progress, word collections or lesson notes to the displayed draft.
        self._book = self.books.currentData()
        self.displayed = Topic(self._book, self.books.currentText(), lesson, self._titles[lesson])
        self.days.setCurrentIndex(self.days.findData(lesson))
        self.days.setToolTip(self.days.currentText())
        self.books.setToolTip(self.books.currentText())
        self.draft = self.store.day(self._book, lesson)
        self._switching = True
        self.editor.setPlainText(self.draft.text if self.draft else "")
        cursor = self.editor.textCursor()
        position = self.draft.cursor if self.draft else -1
        end = self.editor.document().characterCount() - 1
        cursor.setPosition(min(position, end) if position >= 0 else end)
        self.editor.setTextCursor(cursor)
        self._switching = False
        self._position_dirty = False
        self._restore_pending = True
        self._restore_scroll()
        self._day_header()
        away = (self._book, lesson) != (self.topic.book, self.topic.lesson)
        self.back_today.setVisible(away)
        if away:
            keys = list(self._catalog.get(self.topic.book, ("", {}))[1])
            name = f"Day {keys.index(self.topic.lesson)+1:02d}" if self.topic.lesson in keys else "学习日"
            self.back_today.setText(f"返回当前 {name}")

    def _restore_scroll(self):
        if self._restore_pending and self.isVisible():
            self._restore_pending = False
            self._switching = True
            if self.draft and self.draft.scroll >= 0:
                self.editor.verticalScrollBar().setValue(self.draft.scroll)
            else:
                self.editor.ensureCursorVisible()
            self._switching = False

    def showEvent(self, event):
        super().showEvent(event)
        if self._restore_pending:
            QTimer.singleShot(0, self, self._restore_scroll)

    def _position_changed(self):
        if (self._course and self.store and not self._switching and self.isVisible()
                and not self._restore_pending and (self.draft or self.dirty)):
            self._position_dirty = True
            self.timer.start()

    def _select_day(self, index):
        if self.flush():
            self._display_day(self.days.itemData(index))
        else:
            self.days.setCurrentIndex(self.days.findData(self.displayed.lesson))

    def _return_today(self):
        if self.flush():
            self._load_days(self.topic.book, self.topic.lesson)
            self.editor.setFocus()

    def _day_header(self):
        written = bool(self.draft and self.draft.text.strip())
        self.days.setItemIcon(self.days.findData(self.displayed.lesson), self._written_icon if written else QIcon())
        self.saved_icon.setVisible(bool(self.draft))
        self.status.setText("已自动保存" if self.draft else "自动保存")
        stamp = self.draft.updated if self.draft else ""
        self.caption.setText(f"最后编辑  {stamp[5:7]}月{stamp[8:10]}日 {stamp[11:16]}" if stamp else "")
        self.caption.setToolTip(stamp.replace("T", " "))
        self.export_day.setEnabled(written)
        self.export.setEnabled(written or bool(self.store.outline(self._book)))

    def _save_day(self):
        if not self.dirty and not self._position_dirty:
            return True
        position = self.editor.textCursor().position()
        scroll = self.editor.verticalScrollBar().value()
        try:
            if self.dirty:
                text = self.editor.toPlainText()
                if self.draft or text.strip():
                    self.draft = self.store.save(self.displayed, self.draft, text, position, scroll)
                self._day_header()
            elif self.draft:
                self.store.remember(self.draft, position, scroll)
        except sqlite3.IntegrityError:
            self.status.setText("草稿有冲突，请先复制内容")
            return False
        except (sqlite3.Error, OSError):
            self.status.setText("保存失败，请重试")
            return False
        self.dirty = self._position_dirty = False
        return True

    def _export_days(self, single):
        if not self.flush():
            return
        try:
            drafts = {p.topic.lesson: p for p in self.store.pages(self._book) if p.text.strip()}
            keys = [self.displayed.lesson] if single else list(self._labels)
            pages = [replace(drafts[key], topic=replace(drafts[key].topic, subtitle=self._labels[key]))
                     for key in keys if key in drafts]
            if not pages:
                self.status.setText("暂无可导出的草稿")
                return
            title = self.books.currentText()
            suffix = self.days.currentText() if single else "全部学习日"
            name = re.sub(r'[<>:"/\\|?*]', "_", f"{title} - {suffix}")[:100]
            path, _ = QFileDialog.getSaveFileName(self, "导出当天草稿" if single else "导出整门课程草稿",
                                                 name + ".pdf", "PDF (*.pdf)")
            if path:
                export_book(Path(path), title, pages, label="课程草稿")
                self.status.setText("已导出 PDF")
        except (OSError, ValueError, sqlite3.Error) as error:
            QMessageBox.warning(self, "导出失败", str(error))

    def _load(self, book):
        titles = {k: v for k, v in self.store.books().items() if not k.startswith("course:")}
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
            if self._course:
                self._load_days(key)
            else:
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
        if self._switching:
            return
        if self.store:
            self.dirty = True
            self.saved_icon.hide()
            self.status.setText("保存中…")
            if self._course:
                self.export.setEnabled(True)
                self.export_day.setEnabled(True)
            elif not self.pages or self.index == len(self.pages):
                has_text = bool(self.editor.toPlainText().strip())
                self.new.setEnabled(has_text)
                self.history.setEnabled(has_text or bool(self.pages))
                self.export.setEnabled(has_text or bool(self.pages))
            self.timer.start()

    def flush(self):
        self.timer.stop()
        if self._course:
            return self._save_day()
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
        if self._course or not self.flush():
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
