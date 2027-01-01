"""Inline lesson notes and a local, printable per-lesson history."""
from __future__ import annotations

from html import escape
from pathlib import Path
import re
import sqlite3

from PySide6.QtCore import Qt, QSignalBlocker, Signal, Slot
from PySide6.QtWidgets import (
    QGridLayout, QMenu, QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QSizePolicy, QTextBrowser, QVBoxLayout, QWidget,
)
from english_typing_trainer.ui.controls import ChoiceBox
from english_typing_trainer.services.lesson_notes import (
    CATEGORIES, NoteStore, PROMPT, local_note, enrich, summarize,
)
from english_typing_trainer.services.ai_services import text_provider
from english_typing_trainer.services.translation_provider import DeepSeekTranslationProvider
from english_typing_trainer.ui.review_widgets import ReviewIcon, smooth_font
from english_typing_trainer.ui.notebook_pdf import export_book
from english_typing_trainer.ui.translation_tasks import TranslationWorker


def note_html(note, color):
    rows = []
    for label in CATEGORIES:
        lines = []
        for kind, term, description in note.rows:
            if kind == label:
                lines.append(f"{escape(term)}　{escape(description)}")
        if lines:
            rows.append(f'<tr><td width="90" valign="top"><b style="color:{color}">{label}</b></td>'
                        '<td>' + "<br>".join(lines) + "</td></tr>")
    if not rows:
        return "暂无补充用法，可按需生成本句笔记。"
    return '<table width="100%" cellspacing="3" cellpadding="3">' + "".join(rows) + "</table>"


def summary_html(notes, color):
    sections = []
    for kind, records in summarize(notes).items():
        rows = []
        for term, meaning, numbers in records:
            links = "　".join(f'<a style="color:{color}" href="line:{n}">第 {n} 句 ›</a>' for n in numbers)
            # Sentence-pattern notes may already include their Chinese explanation.
            if meaning:
                text = f'<td width="40%">{escape(term)}</td><td>{escape(meaning)}</td>'
            else:
                text = f'<td colspan="2">{escape(term)}</td>'
            rows.append(f'<tr>{text}<td align="right" width="20%">{links}</td></tr>')
        sections.append(f'<div style="color:{color}"><b>▎{kind}</b></div>'
                        '<table width="100%" cellpadding="2">' + "".join(rows) + "</table>")
    return "<br>".join(sections) or "暂无可汇总的笔记。完成单句练习后，笔记会保存在这里。"


def color(widget):
    return "#99edc3" if widget.palette().window().color().lightness() < 128 else "#0b6623"


def rich_label():
    widget = QLabel()
    widget.setFont(smooth_font(widget.font()))
    widget.setTextFormat(Qt.RichText)
    widget.setWordWrap(True)
    widget.setTextInteractionFlags(Qt.LinksAccessibleByMouse | Qt.TextSelectableByMouse)
    widget.setFocusPolicy(Qt.NoFocus)
    widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return widget


class NotePanel(QFrame):
    hints_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("LessonNotes")
        self.setFont(smooth_font(self.font()))
        self.store = None
        self.current = None
        self.topic = None
        self.context = None
        self.jobs = {}
        self.pending = set()
        self.number_map = {}
        self.source_keys = ()
        self.summary = False
        self.notes = []
        self.token = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 6, 12, 10)
        layout.setSpacing(4)
        head = QHBoxLayout()
        self.title = QLabel()
        self.title.setFont(smooth_font(self.title.font()))
        self.title.setProperty("role", "section-title")
        head.addWidget(ReviewIcon("notes"))
        head.addWidget(self.title)
        head.addStretch()
        self.options = QPushButton("∨")
        self.options.setFixedWidth(26)
        self.options.setAccessibleName("笔记补充选项")
        self.options.setToolTip("设置本次练习是否自动补充笔记")
        self.options.setObjectName("NoteOptions")
        menu = QMenu(self.options)
        self.auto = menu.addAction("本课自动补充笔记")
        self.auto.setCheckable(True)
        self.auto.triggered.connect(self.confirm_auto)
        self.options.setMenu(menu)
        self.generate = QPushButton("AI 补充")
        self.generate.setToolTip("仅将本句英文提交给所选服务，结果随笔记保存在本机。")
        self.generate.clicked.connect(self.request)
        self.collapse = QPushButton("收起")
        self.collapse.clicked.connect(self.toggle)
        for w in (self.generate, self.options, self.collapse):
            w.setFocusPolicy(Qt.NoFocus)
            w.setProperty("variant", "ghost")
            head.addWidget(w)
        layout.addLayout(head)
        self.info = QLabel()
        self.info.setProperty("role", "subtitle")
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.entries = QWidget()
        self.entries.setObjectName("NoteRows")
        self.grid = QGridLayout(self.entries)
        self.grid.setContentsMargins(2, 1, 0, 0)
        self.grid.setColumnStretch(1, 1)
        self.grid.setHorizontalSpacing(15)
        self.grid.setVerticalSpacing(5)
        layout.addWidget(self.entries)
        self.body = rich_label()
        self.body.linkActivated.connect(self.open_line)
        layout.addWidget(self.body)
        self.detail = rich_label()
        self.detail.linkActivated.connect(self.open_line)
        layout.addWidget(self.detail)
        self.detail.hide()
        self.info.hide()
        self.hide()

    def bind(self, context, pool):
        self.context, self.pool = context, pool
        self.store = NoteStore(context.database)

    def begin(self, keys=(), numbers=None):
        self.auto.setChecked(False)
        self.source_keys = keys
        self.number_map = numbers or {}
        self.clear()

    def clear(self):
        self.current = self.token = None
        self.topic = None
        self.hide()

    def sentence(self, topic, index, sentence, translation, core, patterns, expressions):
        if not self.store or not topic:
            return []
        self.summary = False
        self.topic, self.sentence_ref = topic, sentence
        key = self.source_keys[index] if index < len(self.source_keys) else str(sentence.sentence_hash)
        item = self.context.course_repository.get_sentence_by_stable_key(key) if self.source_keys else None
        self.current = local_note(key, self.number_map.get(key, index+1), sentence.text,
                                  translation, core, patterns, expressions,
                                  item.alternative_expressions if item else ())
        self.token = (topic.book, topic.lesson, key, self.current.signature)
        self.info.hide()
        try:
            self.store.save(topic, self.current)
        except sqlite3.Error:
            self.status("笔记未能写入，请检查本机存储。")
        self.render()
        if self.auto.isChecked() and not self.current.ai and self.token not in self.pending:
            self.request()
        return self.current.hints

    def show_summary(self, topic):
        if not topic or not self.store:
            self.clear()
            return
        self.topic, self.summary = topic, True
        self.current = self.token = None
        self.info.hide()
        try:
            self.notes = self.store.notes(topic)
        except (sqlite3.Error, ValueError, TypeError):
            self.notes = []
            self.status("暂时无法读取本课笔记。")
        self.render()

    @property
    def preference(self):
        return "summary" if self.summary else "sentence"

    def _render_rows(self):
        while self.grid.count():
            widget = self.grid.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        row = 0
        for category in CATEGORIES:
            lines = ["　".join(filter(None, (term, meaning)))
                     for kind, term, meaning in self.current.rows if kind == category]
            if not lines:
                continue
            tag = QLabel(category)
            tag.setObjectName("NoteTag")
            tag.setAlignment(Qt.AlignCenter)
            tag.setFont(smooth_font(tag.font()))
            self.grid.addWidget(tag, row, 0, Qt.AlignTop)
            value = QLabel()
            value.setObjectName("NoteEntry")
            value.setTextFormat(Qt.PlainText)
            value.setFont(smooth_font(value.font()))
            value.setWordWrap(True)
            value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            value.setTextInteractionFlags(Qt.TextSelectableByMouse)
            value.setText("\n".join(lines))
            self.grid.addWidget(value, row, 1)
            row += 1
        if not row:
            self.grid.addWidget(QLabel("暂无补充用法，可按需生成本句笔记。"), 0, 0, 1, 2)

    def render(self):
        self.detail.hide()
        self.title.setText("本课笔记汇总" if self.summary else "本句笔记")
        if self.summary:
            self.body.setText(summary_html(self.notes, color(self)))
        else:
            self._render_rows()
        self.show()
        try:
            self.set_expanded(self.store.option(self.preference))
        except sqlite3.Error:
            self.set_expanded(True)

    def set_expanded(self, show):
        self.expanded = show
        self.body.setVisible(show and self.summary)
        self.entries.setVisible(show and not self.summary)
        self.detail.hide()
        self.generate.setVisible(show and not self.summary)
        self.options.setVisible(show and not self.summary)
        pending = self.token in self.pending
        ready = self.current and self.current.ai
        self.generate.setText("已缓存" if ready else "生成中…" if pending else "AI 补充")
        self.generate.setEnabled(not ready and not pending)
        self.collapse.setText("收起  ∧" if show else "展开  ∨")

    def toggle(self):
        show = not self.expanded
        self.set_expanded(show)
        try:
            self.store.set_option(self.preference, show)
        except sqlite3.Error:
            self.status("暂时无法保存显示偏好。")

    def open_line(self, url):
        if url == "close":
            self.detail.hide()
            return
        note = next((n for n in self.notes if url == f"line:{n.number}"), None)
        if note:
            self.detail.setText(f'<b>第 {note.number} 句</b>　{escape(note.text)}　'
                                f'<a style="color:{color(self)}" href="close">收起原句</a>'
                                f'<br>{escape(note.translation)}<br>{note_html(note,color(self))}')
            self.detail.show()
            from PySide6.QtWidgets import QScrollArea
            from PySide6.QtCore import QTimer
            parent = self.parentWidget()
            while parent and not isinstance(parent, QScrollArea):
                parent = parent.parentWidget()
            if parent:
                QTimer.singleShot(0, self, lambda: parent.ensureWidgetVisible(self.detail, 0, 4))

    def status(self, message):
        self.info.setText(message)
        self.info.show()

    def confirm_auto(self, checked):
        if checked:
            reply = QMessageBox.question(self, "本课自动生成",
                "本次练习中，每句打完后将英文原句发给所选服务补充笔记，可能产生费用。已缓存的句子会跳过。开启吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            self.auto.setChecked(reply == QMessageBox.Yes)
            if self.auto.isChecked():
                self.request()

    def request(self):
        if not self.current or self.current.ai or self.token in self.pending:
            return
        try:
            provider = text_provider(self.context, self.context.settings_service.get_settings(),
                                     "notes", DeepSeekTranslationProvider, timeout=16, system_prompt=PROMPT)
        except Exception:
            self.auto.setChecked(False)
            self.status("请先在设置中配置笔记服务。现有笔记仍可查看。")
            return
        worker = TranslationWorker(self.context.translation_service, provider, self.sentence_ref)
        self.jobs[worker.signals] = (worker, self.token, self.topic, self.current)
        self.pending.add(self.token)
        worker.signals.completed.connect(self.completed)
        worker.signals.failed.connect(self.failed)
        self.info.hide()
        self.set_expanded(self.expanded)
        self.pool.start(worker)

    @Slot(object,object)
    def completed(self, sentence, result):
        worker, token, topic, note = self.jobs.pop(self.sender())
        self.pending.discard(token)
        try:
            enriched = enrich(note, result)
            if not self.store.save(topic, enriched, asynchronous=True):
                return
        except (ValueError, TypeError, KeyError, sqlite3.Error):
            self.problem(token)
            return
        if token == self.token:
            self.current = enriched
            self.render()
            self.hints_changed.emit()
        elif self.summary and self.topic == topic:
            self.show_summary(topic)

    @Slot(object,object)
    def failed(self, sentence, error):
        worker, token, topic, note = self.jobs.pop(self.sender())
        self.pending.discard(token)
        self.problem(token)

    def problem(self, token):
        if token == self.token:
            self.auto.setChecked(False)
            self.status("AI 补充暂时不可用，已保留本地笔记。可点按重试。")
            self.set_expanded(self.expanded)


class NotesLibrary(QWidget):
    def __init__(self, database):
        super().__init__()
        self.store = NoteStore(database) if database else None
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.course, self.lesson = ChoiceBox(), ChoiceBox()
        for widget in (self.course,self.lesson):
            widget.setSizeAdjustPolicy(ChoiceBox.AdjustToMinimumContentsLengthWithIcon)
            widget.setMinimumContentsLength(6)
            row.addWidget(widget,1)
        self.course.setAccessibleName("选择笔记课程")
        self.lesson.setAccessibleName("选择笔记课时")
        self.export_day = QPushButton("导出本课 PDF")
        self.export_all = QPushButton("导出整本 PDF")
        self.export_all.setProperty("variant","primary")
        self.export_day.clicked.connect(lambda: self.export(False))
        self.export_all.clicked.connect(lambda: self.export(True))
        row.addWidget(self.export_day)
        row.addWidget(self.export_all)
        layout.addLayout(row)
        self.viewer = QTextBrowser()
        self.viewer.setFont(smooth_font(self.viewer.font()))
        self.viewer.setOpenLinks(False)
        self.viewer.anchorClicked.connect(lambda url:self.viewer.scrollToAnchor(url.toString()))
        layout.addWidget(self.viewer, 1)
        self.course.currentIndexChanged.connect(self.reload_lessons)
        self.lesson.currentIndexChanged.connect(self.display)

    def refresh(self):
        self.topics = self.store.topics() if self.store else []
        last = self.course.currentData()
        with QSignalBlocker(self.course):
            self.course.clear()
            for key,title in dict((t.book,t.title) for t in self.topics).items():
                self.course.addItem(title,key)
            self.course.setCurrentIndex(max(0,self.course.findData(last)))
        self.reload_lessons()

    def reload_lessons(self):
        self.days = [t for t in self.topics if t.book == self.course.currentData()]
        last = self.lesson.currentData()
        with QSignalBlocker(self.lesson):
            self.lesson.clear()
            for topic in self.days:
                self.lesson.addItem(topic.subtitle,topic.lesson)
            self.lesson.setCurrentIndex(max(0,self.lesson.findData(last)))
        self.display()

    def display(self):
        for button in (self.export_day, self.export_all):
            button.setEnabled(bool(self.days))
        if not self.days:
            self.viewer.setPlainText("完成单句学习后，可以在这里按课程和课时回看笔记。")
            return
        self.topic = self.days[self.lesson.currentIndex()]
        notes = self.store.notes(self.topic)
        tint = color(self)
        body = [f"<h2>{escape(self.topic.subtitle)}</h2>", "<h3>本课笔记汇总</h3>", summary_html(notes,tint)]
        for note in notes:
            body += [f'<hr><h3><a name="line:{note.number}">第 {note.number} 句</a>　{escape(note.text)}</h3>',
                     f"<p>{escape(note.translation)}</p>",note_html(note,tint)]
        self.viewer.setHtml("".join(body))

    def export(self, all_days):
        label = self.topic.title if all_days else self.topic.subtitle
        default = re.sub(r'[<>:"/\\|?*]', "_", label)[:72] + " - 学习笔记.pdf"
        path, _ = QFileDialog.getSaveFileName(self,"导出学习笔记",default,"PDF (*.pdf)")
        if path:
            try:
                pages = self.store.pages(self.days if all_days else [self.topic])
                export_book(Path(path), self.topic.title, pages, label="学习笔记")
            except (OSError,ValueError,sqlite3.Error) as error:
                QMessageBox.warning(self,"笔记导出失败",str(error))
