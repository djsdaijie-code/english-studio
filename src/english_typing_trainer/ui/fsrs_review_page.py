from __future__ import annotations

from html import escape
from PySide6.QtCore import QSize, Qt, Signal, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QSizePolicy, QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from english_typing_trainer.ui.controls import ChoiceBox
from english_typing_trainer.ui.segmented_control import SegmentedControl
from english_typing_trainer.ui.navigation_icons import navigation_icon
from english_typing_trainer.models.fsrs_review import ReviewQueueItem
from english_typing_trainer.services.vocabulary_learning import DICTIONARY_PUNCTUATION
from english_typing_trainer.ui.recall_widgets import Option, RecallInput, SoundWave
from english_typing_trainer.services.adaptive_review import ReviewExpired, choices
from english_typing_trainer.services.context_gloss import clean_meaning, word_pattern, part_label


class FsrsReviewPage(QWidget):
    scope_requested = Signal(str)
    section_requested = Signal(str)
    play_requested = Signal()
    missing_gloss = Signal(int)
    back_requested = Signal()
    review_finished = Signal()
    rated = Signal()
    stop_requested = Signal()
    reload_requested = Signal()
    defer_requested = Signal(int)
    learning_activity = Signal(str, object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.items: list[ReviewQueueItem] = []
        self.index = 0
        self.attempt = None
        self._busy = False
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
        self.title = QLabel("今日复习")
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
        self.scope.setFocusPolicy(Qt.ClickFocus)
        self.defer_button.setFocusPolicy(Qt.NoFocus)
        self.skip_button.setFocusPolicy(Qt.NoFocus)
        self._build_exercise(body)
        layout.addWidget(scroll, 1)
        root.addWidget(card, 1)
        self.shortcuts = []
        for key in ("A", "B", "C", "D", "Space"):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(lambda k=key: self._shortcut(k))
            shortcut.setEnabled(False)
            self.shortcuts.append(shortcut)

    def _build_exercise(self, body):
        main = QWidget()
        main.setObjectName("StudyCanvas")
        main.setMaximumWidth(860)
        main.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        centered = QHBoxLayout()
        centered.addStretch()
        centered.addWidget(main, 1)
        centered.addStretch()
        body.addLayout(centered)
        body.addStretch()
        self.exercise = main
        box = QVBoxLayout(main)
        box.setContentsMargins(10, 0, 10, 0)
        box.setSpacing(12)

        def label(size=17, bold=False):
            obj = QLabel()
            obj.setAlignment(Qt.AlignCenter)
            obj.setWordWrap(True)
            obj.setTextFormat(Qt.PlainText)
            obj.setStyleSheet(f"font-size:{size}px;font-weight:{'700' if bold else '400'};background:transparent;")
            return obj

        def button(name, action, style="RecallHelp"):
            btn = QPushButton(name)
            btn.setObjectName(style)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(action)
            return btn

        self.kind = button("", lambda: None, "RecallKind")
        self.kind.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.kind.setIconSize(QSize(21,21))
        box.addWidget(self.kind, alignment=Qt.AlignHCenter)
        line = QHBoxLayout()
        line.addStretch()
        self.prompt = label()
        line.addWidget(self.prompt)
        self.audio = button("", self._play, "RecallSmall")
        self.audio.setFixedSize(50,50)
        self.audio.setIconSize(QSize(29,29))
        self.audio.setAccessibleName("朗读单词")
        line.addWidget(self.audio)
        line.addStretch()
        box.addLayout(line)
        self.phonetic = label(23, True)
        self.phonetic.setProperty("role","subtitle")
        self.meaning = label(25, True)
        self.wave = SoundWave()
        self.wave.button.clicked.connect(self._play)
        self.sound_hint = label(17)
        self.sound_hint.setProperty("role","subtitle")
        self.sound_hint.setText("按空格键再听一次")
        for widget in (self.phonetic, self.meaning, self.wave, self.sound_hint):
            box.addWidget(widget)
        self.example = QFrame()
        self.example.setObjectName("RecallExample")
        examples = QVBoxLayout(self.example)
        examples.setContentsMargins(14, 12, 14, 12)
        self.context = label(28)
        self.context.setTextFormat(Qt.RichText)
        self.translation = label(20)
        self.translation.setProperty("role","subtitle")
        examples.addWidget(self.context)
        examples.addWidget(self.translation)
        box.addWidget(self.example)
        self.feedback = label(17, True)
        box.addWidget(self.feedback)
        self.copy_row = QWidget()
        self.copy_row.setObjectName("StudyCanvas")
        row = QHBoxLayout(self.copy_row)
        row.setContentsMargins(2, 0, 2, 0)
        self.instruction = label(17, True)
        self.counter = label(17, True)
        row.addWidget(self.instruction)
        row.addStretch()
        row.addWidget(self.counter)
        box.addWidget(self.copy_row)
        self.input = RecallInput()
        self.input.returnPressed.connect(self._submit)
        self.input.replay.connect(self._play)
        self.input.textEdited.connect(self._activity)
        box.addWidget(self.input)
        self.options = []
        grid = QGridLayout()
        grid.setSpacing(14)
        for i, letter in enumerate("ABCD"):
            option = Option(letter)
            option.clicked.connect(lambda checked=False, index=i: self._choose(index))
            self.options.append(option)
            grid.addWidget(option, i//2, i%2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        box.addLayout(grid)
        helpers = QHBoxLayout()
        self.listen = button("再听一次", self._play)
        self.letter = button("提示下一个字母", self._letter)
        self.unknown = button("我不会", self._wrong)
        for obj in (self.listen, self.letter, self.unknown):
            helpers.addWidget(obj, 1)
        box.addLayout(helpers)
        self.confirm = button("确认输入", self._submit, "StudyStart")
        self.confirm.setIcon(navigation_icon("return","#ffffff",24))
        self.confirm.setIconSize(QSize(24,24))
        self.confirm.setLayoutDirection(Qt.RightToLeft)
        self.confirm.setMinimumSize(285, 48)
        self.confirm.setStyleSheet("font-size:21px;")
        box.addWidget(self.confirm, alignment=Qt.AlignHCenter)
        self.help_button = button("", self._help, "RecallLink")
        box.addWidget(self.help_button, alignment=Qt.AlignHCenter)
        self.hint = label(16)
        self.hint.setProperty("role","subtitle")
        box.addWidget(self.hint)
        self.finish = button("返回复习中心", self.back_requested.emit, "StudyStart")
        box.addWidget(self.finish, alignment=Qt.AlignHCenter)

    def load_queue(self, items, *, state, books, adaptive):
        self.tabs.set_value("review")
        self.state = state
        self.offset = state.rated
        self.books = books
        self.adaptive = adaptive
        self.items = list(items)
        self.index = 0
        self.progress.setRange(0, max(1, self.offset+len(items)+state.deferred))
        self._load_current()

    @property
    def current(self):
        return self.items[self.index] if self.index < len(self.items) else None

    def refresh_counts(self, state):
        self.state = state

    def _load_current(self):
        self.stop_requested.emit()
        self.scroll.verticalScrollBar().setValue(0)
        self.notice = ""
        self.audio_failed = False
        self.audio_pending = False
        self.sound_hint.setText("按空格键再听一次")
        self._busy = False
        item = self.current
        self.attempt = None
        if not item:
            self._render()
            self.review_finished.emit()
            return
        row = self.books.by_id[item.entry.id]
        self.word = item.target_word.translate(DICTIONARY_PUNCTUATION)
        self.pattern = word_pattern(self.word)
        ctx = item.context
        source = next((s for s in row["sources"] if ctx and s.context_id == ctx.id), row["sources"][0])
        self.sentence = source.text or (ctx.source_sentence or ctx.example_en if ctx else "")
        self.zh = source.translation or (ctx.example_zh if ctx and ctx.example_en == self.sentence else "")
        self.source = source
        self.gloss = clean_meaning(source.meaning, self.word)
        self.pos = source.pos
        try:
            self.attempt = self.adaptive.begin(item, row["ids"])
        except ReviewExpired:
            self.reload_requested.emit()
            return
        a = self.attempt
        if not a.wrong:
            self._select_stage()
        if self._save():
            self._render()
            if a.stage != 3 or a.wrong:
                self._play()

    def _select_stage(self):
        a = self.attempt
        # Keep spelling challenges answerable, including phrases and missing context.
        if a.stage == 5 and (" " in self.word or self.word != self.word.lower()):
            self._fallback("保留来源中的大小写和空格，先看词跟打")
        if a.stage >= 3 and not self.gloss:
            self._fallback("先看词跟打，保留原阶段")
        if a.stage == 3 and self.books.by_id[self.current.entry.id].get("sense_count", 1) > 1 and not self.sentence:
            self._fallback("缺少例句，先认识这个意思")
        if a.stage == 3 and len(self.gloss) > 16:
            self._fallback("释义较长，先结合原句跟打")
        if a.stage in (2,3):
            self.answers = choices(self.word, self.gloss, a.stage, a.seed, self.books.entries,
                                   self.current.entry.phonetic)
            if not self.answers:
                self._fallback("没有足够的不同选项，先看词跟打")
        if a.stage == 4 and (not 2 <= len(self.word) <= 18 or " " in self.word):
            self._fallback("这条表达更适合跟打")

    def _fallback(self, message):
        a = self.attempt
        a.stage = 1
        a.fallback = True
        self.notice = message

    def _save(self):
        try:
            self.adaptive.save(self.attempt)
            return True
        except ReviewExpired:
            self.reload_requested.emit()
            return False

    def _render(self):
        a = self.attempt
        stage = (1 if a.wrong else a.stage) if a else 0
        choice = stage in (2, 3)
        self.input.prepare("")
        self.feedback.setText(self.notice)
        self.feedback.setVisible(bool(self.notice))
        self.feedback.setProperty("role","subtitle")
        self.defer_button.setVisible(bool(a))
        self.skip_button.setVisible(bool(a))
        self.finish.setVisible(not a)
        self.copy_row.setVisible(stage == 1)
        self.input.setVisible(stage in (1,4,5))
        self.confirm.setVisible(stage in (1,4,5))
        self.help_button.setVisible(choice or stage == 5)
        self.hint.setVisible(stage in (1,2,3,4))
        self.audio.setVisible(stage in (1,3,4))
        self.wave.setVisible(stage in (2,5))
        self.sound_hint.setVisible(stage in (2,5))
        for obj in (self.listen, self.letter, self.unknown):
            obj.setVisible(stage == 4)
        for option in self.options:
            option.setVisible(choice)
            option.setEnabled(True)
        for shortcut in self.shortcuts:
            shortcut.setEnabled(choice)
        for label in (self.phonetic, self.meaning, self.translation, self.context):
            label.clear()
            label.hide()
        self.example.hide()
        if not a:
            state = self.state
            self.kind.hide()
            self.counts.setText(f"已复习 {state.rated} / {state.rated+state.available+state.deferred} 词")
            self.progress.setValue(state.rated)
            self.prompt.setStyleSheet("font-size:32px;font-weight:700;")
            self.prompt.setText("今日复习已完成" if state.done and state.rated else
                                "今日无需复习" if state.done else "本轮结束")
            self.feedback.setText(state.detail)
            self.feedback.show()
            self.finish.setText("继续复习" if state.available else "返回复习中心")
            return
        position = self.offset+self.index+1
        self.counts.setText(f"第 {position} / {self.progress.maximum()} 词")
        self.progress.setValue(position)
        self.kind.show()
        dark = self.palette().window().color().lightness()<128
        green = "#99edc3" if dark else "#116c35"
        names = ("", "看词跟打", "听音选词", "看词选义", "辅助拼写", "独立拼写")
        icon = ("", "typing", "headset", "reading", "bulb", "typing")[stage]
        self.kind.setText("纠错跟打" if a.wrong else f"阶段 {stage}  ·  {names[stage]}")
        self.kind.setIcon(navigation_icon(icon,green,21))
        for obj, symbol in ((self.audio,"audio"), (self.listen,"audio"), (self.letter,"bulb"), (self.unknown,"help")):
            obj.setIcon(navigation_icon(symbol,green,23))
        headline = self.word if stage in (1,3) else "你听到的是哪个单词？" if stage == 2 else self.gloss
        size = 90 if stage in (1,3) else 38 if stage == 2 else 59
        width = sum(1 if ord(c)>255 else .64 for c in headline)
        size = max(22,min(size,int(680/max(1,width))))
        self._headline_size = size
        self._fit_exercise()
        self.prompt.setText(headline)
        if stage in (1,3):
            phonetic = self.current.entry.phonetic if self.current.entry.normalized_word == self.word.casefold() else ""
            self.phonetic.setText(phonetic)
            self.phonetic.setVisible(bool(phonetic))
            self.meaning.setText("请选择正确的中文意思" if stage == 3 else self._meaning_label())
            self.meaning.show()
        if stage in (1,4):
            self._example(stage,green)
        elif stage == 3 and self.books.by_id[self.current.entry.id].get("sense_count", 1) > 1:
            self.meaning.setText("结合原句，选择这里的意思")
            self._example(1, green)
            self.translation.clear()
            self.translation.hide()
        if choice:
            for option, value in zip(self.options,self.answers):
                option.set_option(value)
            self.help_button.setText("我不知道")
            self.hint.setText("按 A / B / C / D 选择")
        elif stage == 1:
            self.instruction.setText("请对照正确答案跟打" if a.wrong else "请照着单词输入")
            self.counter.setText(f"跟打 {a.copies+1} / {1 if a.meaning_only else 3}")
            self.input.prepare(self.word, placeholder=self.word)
        elif stage == 4:
            self.input.prepare(self.word, prefix=self.word[:1+a.hints])
            self.letter.setEnabled(1+a.hints < len(self.word))
        else:
            self.input.prepare(self.word, placeholder="请输入英文单词")
            self.help_button.setText("想不起来？切换到辅助拼写")
        if not choice:
            self.confirm.setText("确认输入" if stage == 1 else "检查拼写")
            self.hint.setText("按 Enter 确认")
        self._focus()
        if stage == 1 and not self.gloss and self.source.context_id and self.sentence:
            self.missing_gloss.emit(self.source.context_id)

    def refresh_gloss(self, context_id, meaning, pos):
        """Update the label only. A late reply must never reset the input or reveal an answer."""
        a = self.attempt
        if not a or self.source.context_id != context_id or self.gloss or (a.stage != 1 and not a.wrong):
            return
        self.gloss = clean_meaning(meaning, self.word)
        self.pos = part_label(self.word, self.gloss, pos or self.pos)
        self.meaning.setText(self._meaning_label())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.attempt:
            self._fit_exercise()

    def _fit_exercise(self):
        compact = self.height() < 750
        self.exercise.layout().setSpacing(4 if compact else 13)
        size = min(self._headline_size, 52) if compact else self._headline_size
        self.prompt.setStyleSheet(f"font-size:{size}px;font-weight:700;")

    def _example(self, stage, color):
        if stage == 1:
            parts = []
            end = 0
            for match in self.pattern.finditer(self.sentence):
                parts.extend([escape(self.sentence[end:match.start()]), f'<b style="color:{color}">{escape(match[0])}</b>'])
                end = match.end()
            text = "".join(parts)+escape(self.sentence[end:])
        else:
            text = escape(self.pattern.sub("______",self.sentence)) if self.pattern.search(self.sentence) else ""
        self.context.setText(text)
        self.context.setVisible(bool(text))
        zh = self.zh if stage == 1 or not self.pattern.search(self.zh) else ""
        self.translation.setText(zh)
        self.translation.setVisible(bool(zh))
        self.example.setVisible(bool(text))

    def _meaning_label(self):
        if not self.gloss:
            return "暂无中文释义"
        pos = self.pos
        if not pos or self.gloss.startswith(pos) or (self.pos and self.gloss.startswith(self.pos)):
            return self.gloss
        return f"{pos}  {self.gloss}"

    def _focus(self):
        if self.isVisible():
            (self if self.input.isHidden() else self.input).setFocus()
            QTimer.singleShot(0, self, self._ensure_input)

    def _ensure_input(self):
        if self.input.isVisible() and self.input.hasFocus():
            self.scroll.ensureWidgetVisible(self.input, 0, 14)

    def _activity(self, *_):
        if self.current:
            self.learning_activity.emit("typing_activity", self.current.entry.id)

    def _shortcut(self, key):
        if key == "Space":
            self._play()
        else:
            self._choose("ABCD".index(key))

    def _play(self):
        if self.current and self.isVisible() and not self.audio_pending:
            self.play_requested.emit()

    def set_state(self, state, message=""):
        """Speech control used by the shared player; failures never open a dialog."""
        a = self.attempt
        if not a or not self.isVisible():
            return
        if state in ("loading", "playing", "error"):
            self.audio_pending = state == "loading"
            if a.stage == 2 and not a.wrong:
                for option in self.options:
                    option.setEnabled(not self.audio_pending)
        if state == "playing":
            self.audio_failed = False
            self.sound_hint.setText("按空格键再听一次")
        elif state == "loading":
            self.sound_hint.setText("正在准备发音…")
        elif state == "error":
            self.audio_failed = True
            self.sound_hint.setText("暂时无法播放，可切换到辅助拼写")
            if not a.wrong and a.stage == 2:
                self._fallback("暂时无法播放，改为看词跟打，保留原阶段")
                if self._save():
                    self._render()
            elif not a.wrong and a.stage == 4:
                self._message("发音不可用，可点提示查看下一个字母")
            elif not a.wrong and a.stage in (1,3):
                self._message("暂时无法播放，可继续练习")

    def _message(self, text):
        self.feedback.setText(text)
        self.feedback.show()

    def _choose(self, index):
        a = self.attempt
        if not a or self._busy or a.wrong or a.stage not in (2,3):
            return
        if self.audio_pending and a.stage == 2:
            return
        expected = self.word if a.stage == 2 else self.gloss
        if self.answers[index] == expected:
            self._complete()
        else:
            self._wrong()

    def _wrong(self):
        a = self.attempt
        if not a or self._busy or a.wrong:
            return
        a.wrong = True
        a.copies = 0
        self.notice = "再看看这个用法，跟打一次即可" if a.meaning_only else "再熟悉一下这个词，请跟打三遍"
        if self._save():
            self._render()
            self._play()

    def _help(self):
        a = self.attempt
        if not a or a.wrong:
            return
        if a.stage == 2 and self.audio_pending:
            self._fallback("发音尚未就绪，改为看词跟打，保留原阶段")
            if self._save():
                self._render()
            return
        if a.stage != 5:
            self._wrong()
            return
        a.helped = True
        a.stage = 4
        self.notice = "已切换到辅助拼写，本次按有提示完成记录"
        self._select_stage()
        if self._save():
            self._render()

    def _letter(self):
        a = self.attempt
        if not a or a.stage != 4 or a.wrong:
            return
        entered = self.input.prefix + self.input.text()
        correct = 0
        for actual, expected in zip(entered,self.word):
            if actual != expected:
                break
            correct += 1
        a.hints = min(len(self.word)-1,correct)
        a.helped = True
        self.notice = "已使用提示，本次不计独立答对"
        if self._save():
            self._render()

    def _submit(self):
        a = self.attempt
        if not a or self._busy or self.input.isHidden():
            return
        entered = self.input.prefix + self.input.text()
        if not self.input.text().strip() and len(self.input.prefix) < len(self.word):
            self._message("请先输入单词" if not self.input.prefix else "请补全剩余字母")
            return
        if entered.translate(DICTIONARY_PUNCTUATION) != self.word:
            if a.stage == 1 or a.wrong:
                if not a.wrong:
                    a.wrong = True
                    if not self._save():
                        return
                    self._render()
                self._message("请对照上方单词再打一次，注意大小写")
                self.input.selectAll()
                self._play()
            elif self.audio_failed or self.audio_pending:
                if a.stage == 5:
                    self._help()
                else:
                    self._letter()
                    self._message("还没听到发音，已提示下一个字母，本次不算答错")
            else:
                self._wrong()
            return
        if (a.stage == 1 or a.wrong) and not a.meaning_only and a.copies < 2:
            a.copies += 1
            if self._save():
                self.counter.setText(f"跟打 {a.copies+1} / 3")
                self.input.clear()
                self._message("正确，再来一次")
                self._focus()
            return
        self._complete()

    def _complete(self):
        self._busy = True
        try:
            self.adaptive.finish(self.current, self.attempt)
        except ReviewExpired:
            self.reload_requested.emit()
            return
        self.learning_activity.emit("self_rated", self.current.entry.id)
        self.rated.emit()
        self.index += 1
        self._load_current()

    def _defer(self):
        if self.current and not self._busy:
            self.defer_requested.emit(self.current.card.id)
            self._skip()

    def _skip(self):
        if self.current and not self._busy:
            self.learning_activity.emit("next_item", self.current.entry.id)
            self.index += 1
            self._load_current()

    def hideEvent(self, event):
        self.stop_requested.emit()
        super().hideEvent(event)
