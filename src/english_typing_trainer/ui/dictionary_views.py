"""Presentation widgets for the two modes of the floating dictionary."""
from __future__ import annotations

import re
from html import escape

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QScrollArea,
    QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from english_typing_trainer.ui.navigation_icons import navigation_icon


def label(name, text="", *, wrap=False):
    w = QLabel(text)
    w.setObjectName(name)
    w.setTextFormat(Qt.PlainText)
    w.setWordWrap(wrap)
    if wrap:
        w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    w.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return w


def action(text, callback, kind="LookupLink", icon=None):
    b = QPushButton(text)
    b.setObjectName(kind)
    b.setCursor(Qt.PointingHandCursor)
    if icon:
        b.setIcon(navigation_icon(icon, "#198648", 24))
        b.setIconSize(QSize(22, 22))
    b.clicked.connect(callback)
    return b


def line(vertical=False):
    w = QFrame()
    w.setObjectName("LookupRule")
    if vertical:
        w.setFixedWidth(1)
    else:
        w.setFixedHeight(1)
    return w


def mark(text, word, dark=False):
    color = "#89eaa7" if dark else "#096827"
    if not word:
        return escape(text)
    pattern = re.compile(r"(?<![a-zA-Z])" + re.escape(word) + r"(?![a-zA-Z])", re.I)
    parts, start = [], 0
    for match in pattern.finditer(text):
        parts.extend([escape(text[start:match.start()]), f'<b style="color:{color}">{escape(match[0])}</b>'])
        start = match.end()
    return "".join(parts) + escape(text[start:])


class LookupLabel(QLabel):
    """Selectable English text. Preserve native word selection on double-click."""
    picked = Signal(str, object)
    activated = Signal()

    def __init__(self):
        super().__init__()
        self.setTextFormat(Qt.PlainText)
        self.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setToolTip("双击英文单词查词")

    def mousePressEvent(self, event):
        self.activated.emit()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        super().mouseDoubleClickEvent(event)
        if event.button() == Qt.LeftButton and self.hasSelectedText():
            word = self.selectedText().strip(" \t.,!?;:\"()“”")
            if re.fullmatch(r"[a-zA-Z]+(?:[-'’][a-zA-Z]+)*", word):
                self.picked.emit(word, self)


class ScrollBody(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.body = QWidget()
        self.body.setObjectName("LookupBody")
        self.box = QVBoxLayout(self.body)
        self.box.setContentsMargins(2, 0, 3, 0)
        self.box.setSpacing(0)
        self.box.setAlignment(Qt.AlignTop)
        self.setWidget(self.body)


class QuickResult(ScrollBody):
    def __init__(self, card):
        super().__init__()
        self.setAccessibleName("查询结果")
        self.card = card
        self.box.setContentsMargins(4, 3, 4, 6)
        self.box.setSpacing(8)
        head = QHBoxLayout()
        self.term = label("LookupTerm", wrap=True)
        self.term.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        card.phonetic = label("LookupPhonetic", wrap=True)
        card.phonetic.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.play = action("", lambda: card.speak_text(card.input.toPlainText()), icon="audio")
        self.play.setAccessibleName("朗读查询内容")
        self.play.setToolTip("朗读查询内容")
        for w in (self.term, card.phonetic, self.play):
            head.addWidget(w)
        head.addStretch(1)
        self.box.addLayout(head)
        self.meaning = label("LookupMeaning", wrap=True)
        self.meaning.setTextFormat(Qt.RichText)
        self.box.addWidget(self.meaning)
        card.more_button = action("更多释义", card._render_quick)
        card.more_button.setCheckable(True)
        self.box.addWidget(card.more_button, 0, Qt.AlignLeft)
        self.details = label("LookupDetail", wrap=True)
        self.box.addWidget(self.details)
        card.membership = label("LookupMembership", wrap=True)
        self.box.addWidget(card.membership)
        self.rule = line()
        self.box.addWidget(self.rule)
        row = QHBoxLayout()
        self.caption = label("LookupCaption")
        row.addWidget(self.caption, 1)
        self.sentence_audio = action("", lambda: card.speak_text(self.example), icon="audio")
        self.sentence_audio.setToolTip("朗读原句")
        self.sentence_audio.setAccessibleName("朗读原句")
        row.addWidget(self.sentence_audio)
        self.box.addLayout(row)
        self.source = LookupLabel()
        self.source.setObjectName("LookupExample")
        self.source.setTextFormat(Qt.RichText)
        self.source.picked.connect(lambda word, _: card.query_selection(
            word, self.example, self.example_zh, from_long=card._from_long))
        self.zh = label("LookupDetail", wrap=True)
        self.box.addWidget(self.source)
        self.box.addWidget(self.zh)
        card.save_sentence_button = action("☆ 收藏例句", card._save_sentence)
        self.box.addWidget(card.save_sentence_button, 0, Qt.AlignLeft)
        self.clear()

    def clear(self):
        self.example = self.example_zh = self._plain = ""
        self._display_args = None
        for w in (self.term, self.card.phonetic, self.meaning, self.details, self.card.membership,
                  self.caption, self.source, self.zh):
            w.clear()
            w.hide()
        for w in (self.play, self.rule, self.card.more_button, self.sentence_audio, self.card.save_sentence_button):
            w.hide()
        self.verticalScrollBar().setValue(0)

    def toPlainText(self):
        return self._plain

    def setPlainText(self, text):
        self._display_args = None
        self._plain = text
        self.meaning.setText(escape(text))
        self.meaning.setVisible(bool(text))

    def display(self, term, meaning, pos, example, translation, details, contextual, whole=False):
        self._display_args = (term, meaning, pos, example, translation, details, contextual, whole)
        dark = self.term.palette().windowText().color().lightness() > 128
        accent = "#8be4a3" if dark else "#137131"
        card = self.card
        self.term.setText(term)
        self.term.setVisible(bool(term))
        self.play.setVisible(bool(term))
        card.phonetic.setVisible(bool(card.phonetic.text()))
        short = {"adjective":"adj.", "verb":"v.", "noun":"n.", "adverb":"adv.",
                 "preposition":"prep.", "pronoun":"pron."}.get(pos, pos)
        prefix = f'<i style="color:{accent}">{escape(short)}</i>&nbsp; ' if short else ""
        self.meaning.setText(prefix + escape(meaning))
        self.meaning.setVisible(bool(meaning) and not whole)
        card.more_button.setVisible(bool(details))
        expanded = card.more_button.isChecked()
        card.more_button.setText("收起  ∧" if expanded else ("重点表达  ∨" if whole else "更多释义  ∨"))
        self.details.setText("\n".join(details))
        self.details.setVisible(bool(details) and expanded)
        self.example, self.example_zh = example, translation
        self.rule.setVisible(bool(example and not whole))
        self.caption.setText("文中原句" if contextual else "英文原句" if whole else "例句")
        self.source.setText(mark(example, term, dark))
        self.zh.setText(translation)
        self.zh.setVisible(bool(translation))
        for w in (self.source, self.caption, self.sentence_audio, card.save_sentence_button):
            w.setVisible(bool(example))
        card.save_sentence_button.setText("☆ 收藏整句" if whole else "☆ 收藏例句")
        self._plain = "\n".join(x for x in (meaning, self.details.text() if expanded else "",
                                            example if not whole else "", translation if not whole else "") if x)

    def refresh_colors(self):
        if self._display_args:
            self.display(*self._display_args)


class ParallelText(QWidget):
    """A single scroll surface, each bilingual pair shares the height of its taller side."""
    def __init__(self, card):
        super().__init__()
        self.card = card
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        head = QHBoxLayout()
        for title in ("英文原文", "中文译文"):
            side = QHBoxLayout()
            side.addWidget(label("LookupColumn", title), 1)
            if title == "英文原文":
                self.edit = action("编辑", self.edit_source)
                side.addWidget(self.edit)
                side.addWidget(action("粘贴", self.paste, icon="clipboard"))
                head.addLayout(side, 1)
                head.addWidget(line(True))
            else:
                side.addWidget(action("复制译文", card._copy, icon="copy"))
                head.addLayout(side, 1)
        layout.addLayout(head)
        layout.addWidget(line())
        self.stack = QStackedWidget()
        self.draft = QWidget()
        columns = QHBoxLayout(self.draft)
        columns.setContentsMargins(0, 0, 0, 0)
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("粘贴英文原文，按 Ctrl + Enter 翻译")
        self.editor.setAccessibleName("长文英文原文")
        self.editor.setObjectName("LongDraft")
        self.editor.setTabChangesFocus(True)
        columns.addWidget(self.editor, 1)
        columns.addWidget(line(True))
        empty = label("LookupColumn", "译文将逐句显示在这里", wrap=True)
        empty.setAlignment(Qt.AlignTop)
        columns.addWidget(empty, 1)
        self.stack.addWidget(self.draft)
        self.scroll = ScrollBody()
        self.stack.addWidget(self.scroll)
        layout.addWidget(self.stack, 1)
        self.rows = []
        self.active = -1
        self.results = []
        self.edit.hide()

    def toPlainText(self):
        return "\n\n".join(self.results)

    def paste(self):
        text = QApplication.clipboard().text()
        if text.strip():
            self.edit_source()
            self.editor.setPlainText(text)

    def edit_source(self):
        self.stack.setCurrentIndex(0)
        self.edit.hide()
        self.editor.setFocus()

    def clear(self):
        self.results = []
        self.active = -1
        self.rows.clear()
        while self.scroll.box.count():
            w = self.scroll.box.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        self.edit_source()

    def begin(self, parts, saved):
        if [s.text for s in parts] != [r[1].text() for r in self.rows]:
            self.clear()
            for i, part in enumerate(parts):
                frame = QFrame()
                frame.setObjectName("LookupPair")
                cells = QHBoxLayout(frame)
                cells.setContentsMargins(10, 0, 6, 0)
                cells.setSpacing(12)
                left = LookupLabel()
                left.setObjectName("ParallelEnglish")
                right = label("ParallelChinese", wrap=True)
                for w in (left, right):
                    w.setAlignment(Qt.AlignLeft | Qt.AlignTop)
                    w.setContentsMargins(0, 11, 0, 11)
                    w.installEventFilter(self)
                    w.setProperty("pair", i)
                left.setText(part.text)
                left.picked.connect(lambda word, origin, n=i: self.pick(n, word))
                cells.addWidget(left, 1)
                cells.addWidget(line(True))
                zh = QHBoxLayout()
                zh.addWidget(right, 1)
                star = action("★" if part.text in saved else "☆", lambda checked=False, n=i: self.save(n), "PairStar")
                star.setFixedWidth(30)
                star.setToolTip("收藏整句")
                star.setAccessibleName("收藏第 %d 句" % (i+1))
                zh.addWidget(star, 0, Qt.AlignTop)
                cells.addLayout(zh, 1)
                self.scroll.box.addWidget(frame)
                self.rows.append((frame, left, right, star))
            self.highlight(0)
        self.stack.setCurrentIndex(1)
        self.edit.show()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress:
            self.highlight(obj.property("pair"))
        return super().eventFilter(obj, event)

    def highlight(self, i, follow=False):
        if not 0 <= i < len(self.rows):
            return
        old, self.active = self.active, i
        for n in {old, i}:
            if n >= 0:
                frame, left, _, _ = self.rows[n]
                frame.setProperty("activePair", n == i)
                frame.style().unpolish(frame)
                frame.style().polish(frame)
                frame.update()
                if n != i:
                    left.setSelection(0, 0)
        if follow:
            self.scroll.ensureWidgetVisible(self.rows[i][0], 0, 12)

    def pick(self, i, word):
        self.highlight(i)
        _, left, right, _ = self.rows[i]
        self.card.query_selection(word, left.text(), right.text(), from_long=True)

    def update_results(self, results):
        for i in range(len(self.results), len(results)):
            self.rows[i][2].setText(results[i])
        self.results = list(results)

    def save(self, i):
        self.highlight(i)
        _, left, right, star = self.rows[i]
        self.card.save_sentence_requested.emit(left.text(), right.text())
        if left.text() in self.card.saved_sentences():
            star.setText("★")
