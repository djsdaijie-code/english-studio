"""Course writing panel. The typing engine and the microphone never own this input."""
from __future__ import annotations

from dataclasses import dataclass
import sqlite3

from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor, QFont
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QSizePolicy, QTextBrowser,
    QTextEdit, QVBoxLayout, QWidget,
)

from english_typing_trainer.services.sentence_writing import (
    Comparison, FLUENT_DAYS, HINT_NAMES, Hint, LEVELS, WritingStore, compare, hints, structure,
)
from .controls import ChoiceBox
from .shadow_tracks import button, strip
from .theme import resolve_theme


@dataclass
class Draft:
    text: str = ""
    cursor: int = 0
    anchor: int = 0
    assist: int = 0
    count: int = 0
    hint: Hint | str | None = None
    result: Comparison | None = None
    grade: int = 0


def label(name="", text=""):
    obj = QLabel(text)
    obj.setObjectName(name)
    obj.setTextFormat(Qt.PlainText)
    obj.setWordWrap(True)
    return obj


def box(*widgets, name="soft"):
    panel = QFrame()
    panel.setObjectName(name)
    row = QHBoxLayout(panel)
    row.setContentsMargins(18, 12, 18, 12)
    row.setSpacing(14)
    for w, stretch in widgets:
        row.addWidget(w, stretch)
    return panel


class Prompt(QTextBrowser):
    """Anchor spans use native text layout, including line wrapping and DPI changes."""
    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.NoFrame)
        self.setOpenLinks(False)
        self.setFocusPolicy(Qt.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(
            lambda size: self.setFixedHeight(max(46, int(size.height()) + 6)))

    def render_text(self, text, links, selected, dark, size):
        self.clear()
        cursor = self.textCursor()
        fmt = QTextCharFormat()
        fmt.setFontWeight(QFont.Bold)
        fmt.setProperty(QTextCharFormat.FontPixelSize, size)
        fmt.setForeground(QColor("#e5f3ec" if dark else "#14262b"))
        pos = 0
        for i, link in enumerate(links):
            cursor.insertText(text[pos:link.start], fmt)
            mark = QTextCharFormat(fmt)
            mark.setAnchor(True)
            mark.setAnchorHref(str(i))
            mark.setUnderlineStyle(QTextCharFormat.DotLine)
            mark.setUnderlineColor(QColor("#65bb8a"))
            if selected == link:
                mark.setBackground(QColor("#17543e" if dark else "#d8f8de"))
                mark.setForeground(QColor("#9eebbc" if dark else "#107737"))
            cursor.insertText(link.chinese, mark)
            pos = link.start+len(link.chinese)
        cursor.insertText(text[pos:], fmt)


class Expression(QWidget):
    """Match clauses across rows and render the user's input only as plain text."""
    def __init__(self):
        super().__init__()
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(9)
        self.parts = (label("answer"), label("answer"))
        for part in self.parts:
            part.setTextInteractionFlags(Qt.TextSelectableByMouse)
            part.setFocusPolicy(Qt.NoFocus)
            part.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
            line.addWidget(part)
        line.addStretch()

    def display(self, text, result, original, dark):
        pieces = [(text, 1 if result.accepted else 2)]
        if result.split:
            boundary = result.split[int(original)]
            pieces = [(text[:boundary].strip(), int(original)), (text[boundary:].strip(), int(not original))]
        palette = ((("#28475c", "#b9e3ff"), ("#22533a", "#b4f3bd"), ("transparent", "#eff6f1"))
                   if dark else (("#deefff", "#0b477f"), ("#dcf7e2", "#14642a"), ("transparent", "#1c3030")))
        self.parts[1].setVisible(len(pieces) == 2)
        for part, (phrase, shade) in zip(self.parts, pieces):
            bg, fg = palette[shade]
            part.setStyleSheet(f"background:{bg};color:{fg};border-radius:10px;padding:5px 10px;")
            part.setText(phrase)


class WritingPanel(QFrame):
    comparison_changed = Signal(bool)
    position_changed = Signal(int, int)
    request_audio = Signal(str, bool)
    stop_audio = Signal()
    collect = Signal(object)
    explain = Signal(int)
    assess = Signal(int, str)

    def __init__(self):
        super().__init__()
        self.setObjectName("WritingCard")
        self.setFocusPolicy(Qt.StrongFocus)
        self.store = self.context = None
        self.active = self.paused = self.history = False
        self.index = -1
        self.indices = []
        self.drafts = {}
        self.font_px = 34
        self.draft = Draft()
        self.scope = ChoiceBox()
        self.scope.addItems(["全部句子", "尚未熟练", "加入再练"])
        self.scope.setFocusPolicy(Qt.NoFocus)
        self.scope.currentIndexChanged.connect(self.filter_changed)
        self.records = button("掌握记录", self.show_history, symbol="clock")
        self.star = button("收藏整句", self.favorite, symbol="star")
        self.tools = strip(self.scope, self.records, self.star, gap=12)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(34, 24, 34, 24)
        layout.setSpacing(16)
        self.content = QWidget()
        body = QVBoxLayout(self.content)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(16)
        layout.addWidget(self.content)
        self.prompt = Prompt()
        self.prompt.anchorClicked.connect(lambda url: self.word(int(url.toString())))
        self.tip = label("muted")
        self.hint_text = label("hint")
        self.say_hint = button("", self.play_hint, symbol="speaker")
        self.save_hint = button("加入生词", self.add_word, symbol="star")
        self.clue = label("subtle")
        self.banner = box((self.hint_text, 0), (self.say_hint, 0), (self.clue, 1),
                          (self.save_hint, 0), (button("×", self.dismiss), 0))
        self.input = QPlainTextEdit()
        self.input.setObjectName("WritingInput")
        self.input.setPlaceholderText("写下你的英文表达…")
        self.input.setCursorWidth(3)
        self.input.document().documentLayout().documentSizeChanged.connect(self.input_height)
        self.input.setTabChangesFocus(True)
        self.input.textChanged.connect(self.edited)
        self.status = label("green")
        self.substatus = label("muted")
        self.state_row = strip(self.status, None, self.substatus)
        self.fix_title = label("warm")
        self.fix_tip = label("subtle")
        self.fix = box((self.fix_title, 0), (self.fix_tip, 1),
                       (button("看答案", self.reveal, "outline", "eye"), 0), name="correction")

        self.mine, self.model = Expression(), Expression()
        self.my_audio = button("", self.play_mine, symbol="speaker")
        self.my_audio.setToolTip("朗读我的表达。未命中缓存时会提交这段英文给已配置的语音服务。")
        self.my_audio.setAccessibleName("朗读我的表达")
        self.ref_audio = button("", self.play_reference, symbol="speaker")
        for btn in (self.ref_audio, self.my_audio, self.say_hint):
            btn.setIconSize(QSize(27, 27))
        self.ref_audio.setAccessibleName("朗读课程原句")
        self.mine_row = box((label("tag", "我的表达"), 0), (self.mine, 1), (self.my_audio, 0))
        self.model_row = box((label("tag", "课程原句"), 0), (self.model, 1), (self.ref_audio, 0))
        self.verdict = label("verdict")
        self.comment = label("subtle")
        self.explanation = label("subtle")
        self.message = label("muted")
        self.rule = QFrame()
        self.rule.setObjectName("hairline")
        self.rule.setFixedHeight(1)
        self.pattern = button("句型提示", self.show_pattern, "outline", "bulb")
        self.listen = button("听原句", self.play_reference, "outline", "speaker")
        self.answer = button("查看原句", self.reveal, "outline", "eye")
        self.note = button("本句讲解  F2", self.toggle_note, "outline", "book")
        self.ai = button("AI 对照", self.ask_ai, "outline")
        self.ai.setToolTip("仅发送中文题干、课程原句和你的表达给 DeepSeek。可能产生费用，结果仅供参考。")
        self.queue = button("加入再练", self.toggle_queue, "outline", "bookmark")
        self.rewrite = button("再写一次", self.retry, "outline", "again")
        self.submit_button = button("提交对照   Enter", self.confirm, "primary")
        self.actions = strip(self.pattern, self.listen, self.answer, self.note, self.ai, self.queue,
                             None, self.rewrite, self.submit_button, gap=10)
        body.addStretch(1)
        for w in (self.prompt, self.tip, self.banner):
            body.addWidget(w)
        body.addSpacing(4)
        body.addWidget(self.input)
        for w in (self.state_row, self.fix, self.mine_row, self.model_row, self.verdict, self.comment,
                  self.explanation, self.message):
            body.addWidget(w)
        body.addStretch(1)
        body.addWidget(self.rule)
        body.addWidget(self.actions)
        self.table = QWidget()
        self.rows = QVBoxLayout(self.table)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(10)
        layout.addWidget(self.table)
        self.table.hide()
        self.pause_label = label("verdict", "练习已暂停，按 Esc 继续")
        self.pause_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.pause_label)
        self.pause_label.hide()
        self.theme("light")

    def input_height(self, *_):
        lines = min(4, max(1, self.input.document().lineCount()))
        self.input.setFixedHeight(50 + lines * self.input.fontMetrics().lineSpacing())

    def theme(self, theme, px=34):
        self.dark = dark = resolve_theme(theme) == "dark"
        self.font_px = px
        ink, muted, border, bg, soft, green, orange, warm = (
            ("#e6f1ed", "#abc1b8", "#426654", "#1b3028", "#223e33", "#94edaf", "#ffc078", "#473628")
            if dark else
            ("#162a2c", "#60756e", "#cce6d8", "#ffffff", "#effaf4", "#107439", "#a95012", "#fff5e9"))
        self.setStyleSheet(f"""
          QFrame#WritingCard {{background:{bg};border:1px solid {border};border-radius:20px;}}
          QFrame#hairline {{background:{border};border:0;}}
          QLabel, QTextBrowser {{color:{ink};background:transparent;border:0;padding:0;}}
          QLabel#hint, QLabel#tag {{font-size:19px;font-weight:600;color:{green};}}
          QLabel#muted {{font-size:16px;color:{muted};}}
          QLabel#subtle {{font-size:18px;color:{ink};}}
          QLabel#green {{font-size:16px;color:{green};font-weight:600;}}
          QLabel#verdict {{font-size:22px;color:{green};font-weight:600;}}
          QLabel#warm {{font-size:19px;color:{orange};font-weight:600;}}
          QLabel#answer {{font-size:{px-2}px;font-weight:600;}}
          QFrame#soft {{background:{soft};border:1px solid {border};border-radius:14px;}}
          QFrame#correction {{background:{warm};border:1px solid #ecb373;border-radius:14px;}}
          QPlainTextEdit#WritingInput {{font-size:{px+5}px;font-weight:600;color:{ink};background:{bg};
            padding:15px 18px;border:2px solid #71b993;border-radius:15px;selection-background-color:#359b62;}}
          QPlainTextEdit#WritingInput:focus {{border-color:#2baf63;}}
          QPushButton#plain, QPushButton#outline {{font-size:16px;color:{ink};background:transparent;
            border:none;padding:6px 8px;min-height:24px;}}
          QPushButton#outline {{background:{bg};border:1px solid {border};padding:9px 14px;border-radius:11px;}}
          QPushButton#outline:hover,QPushButton#plain:hover {{background:{soft};color:{green};}}
          QPushButton#primary {{font-size:19px;font-weight:600;color:white;background:#0e7739;
            border:none;padding:12px 31px;border-radius:12px;min-height:25px;}}
          QPushButton#primary:hover {{background:#11904b;}}
        """)
        self.input_height()
        if self.active and self.index >= 0:
            self.render()

    def reset(self):
        self.index = -1
        self.active = self.history = self.paused = False
        self.indices = []
        self.drafts.clear()
        self.scope.setCurrentIndex(0)
        self.tools.hide()
        self.tools.setEnabled(True)
        self.pause_label.hide()

    def begin(self, view, index):
        if self.store is None:
            self.store = WritingStore(self.context.database)
        self.keys = view.notes.source_keys
        self.sentences = view.sentences
        self.chinese = view._course_translations
        self.indices = [i for i, key in enumerate(self.keys) if key and i not in view.review_indices
                        and i < len(self.chinese) and self.chinese[i].strip()]
        self.active = True
        self.tools.show()
        if index not in self.filtered():
            self.scope.blockSignals(True)
            self.scope.setCurrentIndex(0)
            self.scope.blockSignals(False)
        self.order = self.filtered()
        if index in self.order:
            self.open(index)
        elif self.order:
            self.open(self.order[0])
        else:
            self.show_history("本句缺少中文题干，请选择其他句子。")

    def filtered(self):
        mode = self.scope.currentIndex()
        if not mode:
            return self.indices.copy()
        choices = []
        for i in self.indices:
            record = self.store.record(self.keys[i])
            if (mode == 1 and record.level < 4) or (mode == 2 and record.queued):
                choices.append(i)
        return choices

    def filter_changed(self):
        if self.active:
            self.order = self.filtered()
            if self.order:
                self.practice(self.order[0])
            else:
                self.show_history("这个范围目前没有句子。")

    def remember(self):
        if self.index < 0:
            return
        cursor = self.input.textCursor()
        self.draft.cursor, self.draft.anchor = cursor.position(), cursor.anchor()
        self.draft.text = self.input.toPlainText()

    def practice(self, index):
        draft = self.drafts.get(index)
        if draft and draft.result and not draft.result.mistake:
            self.drafts[index] = Draft(assist=2)
        self.open(index)

    def open(self, index):
        self.stop_audio.emit()
        self.remember()
        self.index = index
        self.key = self.keys[index]
        self.reference = self.sentences[index].normalized_text
        self.translation = self.chinese[index]
        source = self.context.course_repository.get_sentence_by_stable_key(self.key)
        self.mistakes = source.common_mistakes if source else ()
        self.alternatives = []
        if source:
            self.alternatives = [alt.english for alt in source.alternative_expressions]
            self.alternatives.extend(p[4:].lstrip(" ：:") for p in source.core_patterns if p.startswith("换种说法"))
        stored = self.store.db.connect().execute("""
            SELECT source_word, contextual_meaning_zh FROM vocabulary_contexts
            WHERE item_stable_key=? AND contextual_meaning_zh<>'' ORDER BY is_manual DESC
        """, (self.key,))
        self.links = hints(self.reference, self.translation, source.core_words if source else (), stored)
        self.history = False
        self.table.hide()
        self.content.show()
        self.star.show()
        self.records.setText("掌握记录")
        self.draft = self.drafts.setdefault(index, Draft())
        self.input.blockSignals(True)
        self.input.setPlainText(self.draft.text)
        cursor = self.input.textCursor()
        cursor.setPosition(self.draft.anchor)
        cursor.setPosition(self.draft.cursor, QTextCursor.KeepAnchor)
        self.input.setTextCursor(cursor)
        self.input.blockSignals(False)
        self.explanation.hide()
        self.notice("")
        self.ai.setEnabled(True)
        self.star.setText("收藏整句")
        try:
            if any(s.generated_text == self.reference for s in self.favorites.list_sentences()):
                self.star.setText("已收藏")
        except sqlite3.Error:
            self.notice("暂时无法读取收藏。")
        self.render()
        self.position_changed.emit(index, len(self.sentences))
        self.focus_answer()

    def focus_answer(self):
        if self.paused or self.history or self.comparing:
            self.setFocus(Qt.OtherFocusReason)
        else:
            self.input.setFocus(Qt.OtherFocusReason)

    @property
    def comparing(self):
        return bool(self.draft.result and not self.draft.result.mistake)

    def notice(self, text):
        self.message.setText(text)
        self.message.setVisible(bool(text))

    def set_state(self, state, message=""):
        if state == "error":
            self.notice(message or "暂时无法朗读，请检查语音设置。")

    def render(self):
        d = self.draft
        done = self.comparing
        fix = bool(d.result and d.result.mistake)
        self.comparison_changed.emit(done)
        self.prompt.render_text(self.translation, [] if done else self.links, d.hint, self.dark,
                                self.font_px if done else self.font_px+6)
        self.tip.setVisible(not done and not d.hint)
        self.tip.setText("想不起哪个词？点中文看提示。" if self.links else "可以用自己的说法，想不起来时可用下方提示。")
        self.banner.setVisible(bool(d.hint) and not done)
        if d.hint:
            word = isinstance(d.hint, Hint)
            self.say_hint.setVisible(word)
            self.save_hint.setVisible(word)
            self.hint_text.setText(f"{d.hint.chinese}  →  {d.hint.word}" if word else d.hint)
            self.clue.setText(d.hint.clue if word else "")
        self.input.setVisible(not done)
        self.state_row.setVisible(not done)
        self.fix.setVisible(fix)
        self.mark(d.result.mistake if fix else None)
        if fix:
            self.fix_title.setText(d.result.title)
            self.fix_tip.setText(d.result.explanation)
        record = self.store.record(self.key)
        aid = max(d.assist, record.aid)
        self.status.setText("●  " + ("修改中" if fix else "已看过原句" if aid == 2 else
                                    "借助提示作答" if aid else "独立作答中"))
        self.substatus.setText(f"已用 {d.count} 次提示" if d.count else "可用自己的说法")
        for widget in (self.mine_row, self.model_row, self.verdict, self.comment, self.note, self.rewrite):
            widget.setVisible(done)
        self.queue.setVisible(done or fix)
        self.queue.setText("移出再练" if record.queued else "加入再练")
        self.pattern.setVisible(not done and not fix)
        self.listen.setVisible(not done)
        self.answer.setVisible(not done)
        self.ai.setVisible(done and d.result.kind == "unknown")
        self.submit_button.setText("下一句   Enter" if done else "重新提交   Enter" if fix else "提交对照   Enter")
        if done:
            self.mine.display(d.text or "尚未作答", d.result, False, self.dark)
            self.model.display(self.reference, d.result, True, self.dark)
            self.my_audio.setEnabled(bool(d.text))
            self.verdict.setText(("↔  " if d.result.split else "") + d.result.title)
            status = LEVELS[d.grade] if d.grade else ""
            if d.grade == 3 and record.level == 4:
                status = LEVELS[4]
            detail = f"　·　已用 {d.count} 次提示" if d.count else ""
            self.comment.setText(d.result.explanation)
            self.tip.setText(status + detail if status else detail.strip("　·"))
            self.tip.setVisible(bool(self.tip.text()))

    def mark(self, span):
        if not span:
            self.input.setExtraSelections([])
            return
        sel = QTextEdit.ExtraSelection()
        sel.cursor = self.input.textCursor()
        for pos, mode in zip(span, (QTextCursor.MoveAnchor, QTextCursor.KeepAnchor)):
            sel.cursor.setPosition(len(self.draft.text[:pos].encode("utf-16-le"))//2, mode)
        sel.format.setBackground(QColor("#754421" if self.dark else "#ffead5"))
        sel.format.setUnderlineColor(QColor("#ea8920"))
        sel.format.setUnderlineStyle(QTextCharFormat.SingleUnderline)
        self.input.setExtraSelections([sel])

    def edited(self):
        if self.draft.result and self.draft.result.mistake:
            self.mark(None)
        self.notice("")

    def assistance(self, kind, detail=""):
        self.store.hint(self.key, kind, detail)
        self.draft.assist = max(self.draft.assist, 2 if kind in ("answer", "switch") else 1)
        if kind != "switch":
            self.draft.count += 1
        self.render()
        self.focus_answer()

    def word(self, i):
        self.draft.hint = self.links[i]
        self.save_hint.setText("加入生词")
        self.assistance("word", self.links[i].word)

    def add_word(self):
        self.collect.emit(self.draft.hint)
        self.focus_answer()

    def show_pattern(self):
        self.draft.hint = structure(self.reference)
        self.assistance("pattern")

    def dismiss(self):
        self.draft.hint = None
        self.render()
        self.focus_answer()

    def play_hint(self):
        self.request_audio.emit(self.draft.hint.word, False)
        self.focus_answer()

    def play_mine(self):
        if self.draft.text:
            self.request_audio.emit(self.draft.text, False)

    def play_reference(self):
        if not self.comparing:
            self.assistance("listen")
        self.request_audio.emit(self.reference, True)

    def reveal(self):
        self.remember()
        reason = self.draft.result.solution if self.draft.result else ""
        self.draft.result = Comparison("reveal", "这里为什么这样写" if reason else "对照原句，再试一次",
                                       reason or "看过原句后的重写会记录为借助答案完成。")
        self.draft.hint = None
        self.assistance("answer")

    def confirm(self):
        if self.history or self.paused:
            return
        if self.comparing:
            rest = self.order[self.order.index(self.index)+1:] if self.index in self.order else []
            if rest:
                self.practice(rest[0])
            else:
                self.show_history("本轮已结束，点任意一句可以再练。")
            return
        self.remember()
        if not self.draft.text.strip():
            self.notice("请先写下你的表达，或者点击「查看原句」。")
            self.focus_answer()
            return
        self.stop_audio.emit()
        self.notice("")
        d = self.draft
        result = compare(d.text, self.reference, self.alternatives, self.mistakes)
        d.grade = self.store.submit(self.key, d.text, result, d.assist)
        d.result, d.hint = result, None
        if result.mistake:
            d.assist = max(1, d.assist)
            d.count += 1
        else:
            d.assist = 2
        self.render()
        self.focus_answer()

    def retry(self):
        self.stop_audio.emit()
        self.drafts[self.index] = Draft(assist=2)
        self.open(self.index)

    def toggle_note(self):
        if not self.explanation.isHidden():
            self.explanation.hide()
            return
        self.explanation.show()
        self.explain.emit(self.index)
        self.focus_answer()

    def ask_ai(self):
        self.assess.emit(self.index, self.draft.text)
        self.focus_answer()

    def toggle_queue(self):
        self.store.toggle(self.key)
        self.render()
        self.focus_answer()

    def favorite(self):
        if self.star.text() != "已收藏":
            try:
                self.favorites.save(self.reference, self.translation)
                self.star.setText("已收藏")
            except (sqlite3.Error, ValueError):
                self.notice("暂时无法收藏。")
        self.focus_answer()

    def show_history(self, message=""):
        if self.history and not message and self.index in self.order:
            self.open(self.index)
            return
        self.stop_audio.emit()
        self.remember()
        self.history = True
        self.comparison_changed.emit(False)
        self.star.hide()
        self.content.hide()
        self.table.show()
        while self.rows.count():
            item = self.rows.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self.rows.addWidget(label("verdict", "本课掌握记录"))
        self.rows.addWidget(label("muted", (message or "") + f"在 {FLUENT_DAYS} 个不同日期独立完成，记为熟练掌握。"))
        self.order = self.filtered()
        self.records.setText("返回作答" if self.index in self.order else "掌握记录")
        for i in self.order:
            r = self.store.record(self.keys[i])
            title = label("subtle", f"{i+1:02d}　{self.chinese[i]}")
            title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            counts = label("muted", f"{r.attempts} 次作答　{sum(v for k,v in r.hints.items() if k != 'switch')} 次提示　独立 {r.days} 天")
            counts.setWordWrap(False)
            badge = label("green", r.label)
            badge.setFixedWidth(76)
            counts.setToolTip("　".join(f"{HINT_NAMES[k]} {v} 次" for k,v in r.hints.items()))
            def start(checked=False, index=i):
                self.practice(index)
            def toggle(checked=False, key=self.keys[i]):
                self.store.toggle(key)
                self.show_history("已更新再练列表。")
            row = box((title, 1), (badge, 0), (counts, 0),
                      (button("移出再练" if r.queued else "加入再练", toggle), 0),
                      (button("练习", start, "outline"), 0))
            self.rows.addWidget(row)
        self.rows.addStretch(1)
        self.focus_answer()

    def pause(self):
        self.paused = not self.paused
        self.stop_audio.emit()
        self.content.setVisible(not self.history and not self.paused)
        self.table.setVisible(self.history and not self.paused)
        self.pause_label.setVisible(self.paused)
        self.tools.setEnabled(not self.paused)
        self.focus_answer()

    def handle_key(self, event):
        if event.modifiers() != Qt.NoModifier or self.paused or self.history:
            return False
        key = event.key()
        if key in (Qt.Key_Return, Qt.Key_Enter):
            if not event.isAutoRepeat():
                self.confirm()
            return True
        if self.comparing and key in (Qt.Key_F2, Qt.Key_Space):
            if not event.isAutoRepeat():
                self.toggle_note() if key == Qt.Key_F2 else self.play_reference()
            return True
        return False
