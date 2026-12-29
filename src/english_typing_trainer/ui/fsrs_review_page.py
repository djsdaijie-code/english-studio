from __future__ import annotations

import re
from html import escape
from PySide6.QtCore import QSize, Qt, Signal, QTimer
from PySide6.QtGui import QColor, QKeyEvent, QKeySequence, QShortcut, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from english_typing_trainer.ui.controls import ChoiceBox
from english_typing_trainer.ui.segmented_control import SegmentedControl
from english_typing_trainer.ui.navigation_icons import navigation_icon
from english_typing_trainer.models.fsrs_review import ReviewQueueItem
from english_typing_trainer.ui.practice_view import PracticeInputEdit


class FsrsReviewPage(QWidget):
    scope_requested = Signal(str)
    section_requested = Signal(str)
    play_requested = Signal()
    back_requested = Signal()
    review_finished = Signal()
    rating_requested = Signal(int, str)
    defer_requested = Signal(int)
    learning_activity = Signal(str, object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.items: list[ReviewQueueItem] = []
        self.index = 0
        self.typed = ""
        self.errors = 0
        self._revealed = False
        self._deferred = 0
        self._skipped = 0
        self._build()

    def _build(self):
        self.setFocusPolicy(Qt.StrongFocus)
        self.sources = {}
        self.offset = 0
        self.state = None
        root = QVBoxLayout(self)
        root.setContentsMargins(23,17,23,20)
        root.setSpacing(13)
        header = QHBoxLayout()
        self.title = QLabel("学习本")
        self.title.setProperty("role","page-title")
        header.addWidget(self.title,1)
        self.tabs = SegmentedControl([("今日复习","review"),("生词","words"),("收藏句子","sentences"),("学习笔记","notes")])
        self.tabs.set_value("review")
        self.tabs.value_changed.connect(self.section_requested.emit)
        header.addWidget(self.tabs)
        root.addLayout(header)
        card = QFrame()
        card.setObjectName("HomePanel")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(24,16,24,14)
        layout.setSpacing(7)
        top = QHBoxLayout()
        self.scope = ChoiceBox()
        self.scope.setAccessibleName("选择复习范围")
        self.scope.setMinimumContentsLength(10)
        self.scope.setSizeAdjustPolicy(ChoiceBox.AdjustToMinimumContentsLengthWithIcon)
        self.scope.setMaximumWidth(360)
        self.scope.activated.connect(lambda: self.scope_requested.emit(self.scope.currentData()))
        top.addWidget(self.scope)
        top.addStretch()
        self.counts = QLabel()
        self.counts.setStyleSheet("font-size:16px;font-weight:600;")
        top.addWidget(self.counts)
        top.addSpacing(15)
        self.defer_button = QPushButton("稍后复习")
        self.defer_button.setToolTip("推迟 10 分钟，不会计为已评分")
        self.defer_button.setProperty("variant","home-outline")
        self.defer_button.clicked.connect(self._defer)
        top.addWidget(self.defer_button)
        self.skip_button = QPushButton("跳过")
        self.skip_button.setProperty("variant","ghost")
        self.skip_button.clicked.connect(self._skip)
        top.addWidget(self.skip_button)
        layout.addLayout(top)
        self.progress = QProgressBar()
        self.progress.setObjectName("StudyProgress")
        self.progress.setFixedHeight(10)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        self.position = QLabel()
        self.position.setProperty("role","subtitle")
        layout.addWidget(self.position)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        scroll.setObjectName("StudyCenter")
        content.setObjectName("StudyCanvas")
        scroll.setWidget(content)
        self.scroll = scroll
        body = QVBoxLayout(content)
        body.setContentsMargins(10,6,10,6)
        body.setSpacing(9)
        body.addStretch()
        self.kind = QLabel()
        self.kind.setObjectName("StudyKind")
        body.addWidget(self.kind,alignment=Qt.AlignHCenter)
        line = QHBoxLayout()
        line.addStretch()
        self.prompt = QLabel()
        self.prompt.setMaximumWidth(760)
        line.addWidget(self.prompt)
        self.audio = QPushButton()
        self.audio.setIcon(navigation_icon("audio",size=25))
        self.audio.setIconSize(QSize(25,25))
        self.audio.setFixedSize(46,46)
        self.audio.setObjectName("StudyAudio")
        self.audio.setAccessibleName("朗读单词")
        self.audio.clicked.connect(self.play_requested.emit)
        line.addWidget(self.audio)
        line.addStretch()
        body.addLayout(line)
        self.phonetic = QLabel()
        self.phonetic.setProperty("role", "subtitle")
        self.phonetic.setStyleSheet("font-size:25px;")
        self.context = QLabel()
        self.context.setStyleSheet("font-size:32px;")
        self.origin = QLabel()
        self.origin.setProperty("role","subtitle")
        self.origin.setStyleSheet("font-size:17px;")
        for label in (self.prompt, self.phonetic, self.context, self.origin):
            label.setTextFormat(Qt.PlainText)
            label.setAlignment(Qt.AlignCenter)
            label.setWordWrap(True)
        body.addWidget(self.phonetic)
        body.addWidget(self.context)
        body.addWidget(self.origin)
        self.input = PracticeInputEdit()
        self.input.setObjectName("WordLearningInput")
        self.input.setFixedSize(550,62)
        self.input.setLineWrapMode(PracticeInputEdit.LineWrapMode.NoWrap)
        self.input.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.input.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.input.key_received.connect(self._key)
        body.addWidget(self.input, alignment=Qt.AlignHCenter)
        self.feedback = QLabel()
        self.feedback.setTextFormat(Qt.PlainText)
        self.feedback.setWordWrap(True)
        self.feedback.setAlignment(Qt.AlignCenter)
        self.feedback.setStyleSheet("font-size:21px;font-weight:600;")
        body.addWidget(self.feedback)
        body.addStretch()
        layout.addWidget(scroll,1)
        self.reveal = QPushButton("显示答案")
        self.reveal.setObjectName("StudyStart")
        self.reveal.setMinimumSize(265,56)
        self.reveal.setStyleSheet("font-size:22px;")
        self.reveal.clicked.connect(self._reveal)
        self.hint = QLabel("按空格键显示答案")
        self.hint.setProperty("role","subtitle")
        layout.addWidget(self.reveal,alignment=Qt.AlignHCenter)
        layout.addWidget(self.hint,alignment=Qt.AlignHCenter)
        self.ratings = QHBoxLayout()
        self.ratings.addStretch()
        self.rating_buttons = []
        for text, value in (("忘记了","again"),("困难","hard"),("记得","good"),("很熟","easy")):
            button = QPushButton(text)
            button.setMinimumWidth(120)
            button.setProperty("variant","primary" if value=="good" else "home-outline")
            button.clicked.connect(lambda checked=False, rating=value: self._rate(rating))
            self.ratings.addWidget(button)
            self.rating_buttons.append(button)
        self.ratings.addStretch()
        layout.addLayout(self.ratings)
        self.finish = QPushButton("返回生词")
        self.finish.setProperty("variant","home-outline")
        self.finish.clicked.connect(self.back_requested.emit)
        layout.addWidget(self.finish,alignment=Qt.AlignHCenter)
        root.addWidget(card,1)
        for btn in (self.reveal,self.audio,self.defer_button,self.skip_button):
            btn.setFocusPolicy(Qt.NoFocus)
        self.space = QShortcut(QKeySequence(Qt.Key_Space),self)
        self.space.setContext(Qt.WidgetWithChildrenShortcut)
        self.space.activated.connect(self._reveal)
        self.space.setAutoRepeat(False)

    def load_queue(self, items, *, state=None, sources=None):
        self.tabs.set_value("review")
        self.finish.setText("返回生词")
        self.state = state
        self.offset = state.rated if state else 0
        self.sources = sources or {}
        self.items = list(items)
        self.index = self._deferred = self._skipped = 0
        self.progress.setRange(0, max(1,self.offset+len(items)+(state.deferred if state else 0)))
        self._load_current()

    def refresh_counts(self, state):
        self.state = state
        self.counts.setText(f"待复习 {state.due} 张   ·   新卡 {state.new} 张" +
                            (f"   ·   稍后 {state.deferred} 张" if state.deferred else ""))

    @property
    def current(self):
        return self.items[self.index] if self.index < len(self.items) else None

    def _load_current(self):
        item = self.current
        self.typed = ""
        self.errors = 0
        self._revealed = False
        self.input.clear()
        self.feedback.clear()
        self.feedback.hide()
        self.origin.clear()
        self.phonetic.clear()
        self.context.setTextFormat(Qt.PlainText)
        self.audio.hide()
        self.finish.setVisible(not item)
        for button in self.rating_buttons:
            button.hide()
        for button in (self.defer_button,self.skip_button,self.hint,self.reveal):
            button.setVisible(bool(item))
        self.space.setEnabled(bool(item and item.card.card_type=="meaning"))
        self.input.hide()
        self.progress.setValue(min(self.offset+self.index+1,self.progress.maximum()))
        self.scroll.verticalScrollBar().setValue(0)
        if not item:
            rated = self.index-self._deferred-self._skipped
            self.position.setText(f"共 {len(self.items)} 张")
            self.kind.setText("本轮复习已结束")
            self.prompt.setStyleSheet("font-size:32px;font-weight:bold")
            self.prompt.setText(f"已评分 {rated} 张")
            self.context.setText(f"稍后复习 {self._deferred} 张 · 跳过 {self._skipped} 张")
            if self.state:
                state = self.state
                self.kind.setText("今日复习已完成" if state.done and state.rated else
                                  "今日无需复习" if state.done else "本轮结束")
                self.prompt.setText(f"已评分 {state.rated} 张")
                self.context.setText(state.detail if not state.done else "可以返回学习本继续自由练习")
                self.position.setText(f"已评分 {state.rated} / {state.rated+state.available+state.deferred} 张")
                self.progress.setValue(state.rated)
                self.finish.setText("继续复习" if state.available else "返回生词")
            self.review_finished.emit()
            return
        self.position.setText(f"第 {self.offset+self.index+1} / {self.progress.maximum()} 张")
        spelling = item.card.card_type == "spelling"
        self.kind.setText("回忆拼写" if spelling else "回忆词义")
        source = self.sources.get(item.context.id) if item.context else None
        sentence = (item.context.source_sentence or item.context.example_en) if item.context else ""
        self._sentence = sentence
        self._source = source
        self._meaning = (item.context.contextual_meaning_zh if item.context else "") or (source.meaning if source else "")
        self._pattern = re.compile(r"(?<![a-z])"+re.escape(item.target_word).replace("'", "['‘’]").replace(r"\-", "[-–—]")+r"(?![a-z])", re.I)
        self.reveal.setText("显示答案")
        if spelling:
            self.prompt.setStyleSheet("font-size:30px;font-weight:bold;")
            masked = self._pattern.sub("___", sentence)
            hint = self._meaning if self._meaning and not self._pattern.search(self._meaning) else ""
            self.prompt.setText(hint or "补全原句中的单词" if masked != sentence else hint or "试着回忆拼写")
            self.context.setText(masked if masked != sentence else "")
            self.input.setEnabled(True)
            self.input.show()
            self.input.setPlaceholderText(f"输入英文原词形，区分大小写，共 {len(item.target_word)} 个字符")
            self.hint.setText("直接输入拼写，或按空格键显示答案")
            QTimer.singleShot(0,self,self.input.setFocus)
        else:
            self._show_word(item)
            self.hint.setText("按空格键显示答案")
            QTimer.singleShot(0,self,self.setFocus)

    def _show_word(self,item):
        word = item.target_word
        self.prompt.setStyleSheet(f"font-size:{max(26,min(90,760//max(1,len(word))))}px;font-weight:700;")
        self.prompt.setText(word)
        self.phonetic.setText(item.entry.phonetic or "")
        self.audio.show()
        self.origin.setText(f"来自「{self._source.title}」" if self._source else "")
        if item.card.card_type == "meaning":
            color = "#86dfaa" if self.palette().window().color().lightness()<128 else "#14783e"
            pieces = []
            end = 0
            for match in self._pattern.finditer(self._sentence):
                pieces.extend([escape(self._sentence[end:match.start()]), f'<b style="color:{color}">{escape(match[0])}</b>'])
                end = match.end()
            self.context.setTextFormat(Qt.RichText)
            self.context.setText("".join(pieces)+escape(self._sentence[end:]))
        else:
            self.context.setText(self._sentence)

    def _key(self, event: QKeyEvent) -> None:
        item = self.current
        if item is None or item.card.card_type != "spelling" or self._revealed:
            return
        if event.key() == Qt.Key.Key_Backspace:
            if self.typed:
                self.typed = self.typed[:-1]
                self._render()
                self.learning_activity.emit("typing_activity", item.entry.id)
            return
        if event.key() == Qt.Key_Space and (not self.typed or " " not in item.target_word):
            if not event.isAutoRepeat():
                self._reveal()
            return
        text = event.text()
        if len(text) != 1 or not text.isprintable() or (text.isspace() and " " not in item.target_word):
            return
        self.learning_activity.emit("typing_activity", item.entry.id)
        self.typed += text
        expected = item.target_word
        index = len(self.typed) - 1
        if index >= len(expected) or text != expected[index]:
            self.errors += 1
        self._render()
        if len(self.typed) >= len(expected):
            self._reveal()

    def _render(self) -> None:
        item = self.current
        if item is None:
            return
        expected = item.target_word
        cursor = QTextCursor(self.input.document())
        self.input.clear()
        for index, character in enumerate(self.typed):
            fmt = QTextCharFormat()
            if index >= len(expected) or character != expected[index]:
                fmt.setForeground(QColor("#c74444"))
                fmt.setBackground(QColor("#fee2e2"))
            cursor.insertText(character, fmt)
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.input.setTextCursor(cursor)
        self.input.ensureCursorVisible()

    def _reveal(self) -> None:
        item = self.current
        if item is None or self._revealed:
            return
        self._revealed = True
        self.space.setEnabled(False)
        self.hint.hide()
        self.feedback.show()
        self._show_word(item)
        if item.card.card_type == "spelling":
            self.input.setEnabled(False)
            self.input.setVisible(bool(self.typed))
            if len(self.typed) < len(item.target_word):
                self.learning_activity.emit("spelling_revealed", item.entry.id)
            if item.context and item.context.source_sentence:
                self.context.setText(item.context.source_sentence)
            if self.typed == item.target_word:
                self.feedback.setText("拼写正确，请选择熟悉程度。")
            else:
                self.feedback.setText(f"标准拼写为 {item.target_word}")
        else:
            self.learning_activity.emit("meaning_revealed", item.entry.id)
            meaning = self._meaning
            self.feedback.setText(meaning or "暂无中文讲解，可根据来源句自评。")
        self.reveal.hide()
        for button in self.rating_buttons:
            button.show()

    def _rate(self, rating: str) -> None:
        item = self.current
        if item is None or not self._revealed:
            return
        self._revealed = False
        self.learning_activity.emit("self_rated", item.entry.id)
        self.rating_requested.emit(item.card.id or 0, rating)
        self.index += 1
        self._load_current()

    def _defer(self) -> None:
        item = self.current
        if item is None:
            return
        self.defer_requested.emit(item.card.id or 0)
        self.learning_activity.emit("next_item", item.entry.id)
        self._deferred += 1
        self.index += 1
        self._load_current()

    def _skip(self) -> None:
        item = self.current
        if item is None:
            return
        self.learning_activity.emit("next_item", item.entry.id)
        self._skipped += 1
        self.index += 1
        self._load_current()
