from __future__ import annotations

import hashlib
import re

from PySide6.QtCore import QEvent, QPoint, QRect, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QListWidget, QPlainTextEdit, QSizeGrip, QStackedWidget,
    QTabBar, QToolButton, QVBoxLayout, QWidget,
)

from english_typing_trainer.services.saved_sentences import SavedSentenceService
from english_typing_trainer.services.sentence_segmentation import SentenceSegmentationService
from english_typing_trainer.ui.dictionary_views import ParallelText, QuickResult, action, label, line
from english_typing_trainer.ui.navigation_icons import navigation_icon
from english_typing_trainer.models.sentence import ArticleSentence
from english_typing_trainer.services.ai_services import text_provider
from english_typing_trainer.services.translation_provider import (
    PROMPT_VERSION, DeepSeekTranslationProvider, TranslationProviderError,
)
from english_typing_trainer.services.dictionary_provider import (
    WORD_LOOKUP_PROMPT, WORD_LOOKUP_VERSION, DictionaryResult, FreeDictionaryProvider, word_lookup,
)
from english_typing_trainer.ui.translation_tasks import TranslationWorker
from english_typing_trainer.ui.vocabulary_tasks import VocabularyTask
from english_typing_trainer.ui.speech_controls import SpeechControls
from english_typing_trainer.ui.theme import resource_root
from english_typing_trainer.ui.book_drawer import BookDrawer
from english_typing_trainer.ui.book_widgets import UndoBar
from english_typing_trainer.services.lexicon import PHRASES, lemma


def lookup_segments(text: str, *, namespace: str = "dictionary-card-v1") -> list[ArticleSentence]:
    text = text.strip()
    if not text:
        raise ValueError("请先粘贴英文单词、句子或段落。")
    if len(text) > 20000:
        raise ValueError("一次最多查询 20,000 个字符，请分次粘贴。")
    # Bound each request to the existing provider's output budget, keeping order.
    chunks = []
    for paragraph in text.splitlines():
        remaining = paragraph.strip()
        while remaining:
            end = min(600, len(remaining))
            if end < len(remaining):
                boundary = remaining.rfind(" ", 0, end)
                if boundary > 300:
                    end = boundary
            chunk, remaining = remaining[:end], remaining[end:].lstrip()
            key = hashlib.sha256((namespace + ":" + chunk).encode("utf-8")).hexdigest()
            chunks.append(ArticleSentence(None, None, None, len(chunks), chunk, chunk, key, 0, len(chunk)))
    return chunks


class DictionarySpeech(SpeechControls):
    failed = Signal(str)

    def set_state(self, state, message=""):
        super().set_state(state, message)
        if state == "error":
            self.failed.emit(message)


class DictionaryCard(QWidget):
    return_requested = Signal()
    speech_requested = Signal(str, float, object)
    stop_speech_requested = Signal()
    save_word_requested = Signal(str, str, str, str)
    save_sentence_requested = Signal(str, str)
    dictionary_ready = Signal(str, object)
    mastery = Signal(int, bool)

    def __init__(self, context, pool, parent=None):
        super().__init__(parent, Qt.Window | Qt.FramelessWindowHint)
        self.context, self.pool = context, pool
        self.setWindowTitle("拾句 · 随手词典")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.prefs = QSettings(str(context.paths.data_dir / "dictionary.ini"), QSettings.IniFormat)
        self._generation = 0
        self._workers = set()
        self._dictionary_cache = {}
        self._dictionary_requests = {}
        self._translation_requests = {}
        self._active_mode = 0
        self._snapshots = {}
        self._origin = ("", "")
        self._from_long = False
        self._busy = False
        self._parts, self._index = [], 0
        self._drag = None
        self._reading = None
        self._positioned = False
        self._before_expand = None
        self._long_scroll = 0
        self._recent = self.prefs.value("recent", [], type=list)
        self.setMinimumSize(392, 396)
        self.resize(428, 600)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("Dictionary")
        outer.addWidget(frame)
        shell = QHBoxLayout(frame)
        shell.setContentsMargins(1, 1, 1, 1)
        shell.setSpacing(0)
        self.drawer = BookDrawer()
        self.drawer.hide()
        self.drawer.mastery.connect(self.mastery)
        self.drawer.preview.connect(self._preview_entry)
        self.drawer.collapse.clicked.connect(self._toggle_drawer)
        shell.addWidget(self.drawer)
        pane = self.lookup_pane = QWidget()
        shell.addWidget(pane, 1)
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(17, 9, 17, 15)
        layout.setSpacing(6)
        self.header = QFrame()
        self.header.installEventFilter(self)
        head = QHBoxLayout(self.header)
        head.setContentsMargins(0, 0, 0, 0)
        icon = label("LookupLogo")
        icon.setPixmap(navigation_icon("reading", "#138342", 27).pixmap(27, 27))
        self.lookup_title = label("LookupTitle", "随手词典")
        for w in (icon, self.lookup_title):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
            head.addWidget(w)
        head.addStretch()
        self.pin_button = QToolButton()
        self.pin_button.setObjectName("DictionaryPinButton")
        self.pin_button.setFixedSize(35, 35)
        self.pin_button.setIconSize(QSize(22, 22))
        self.pin_button.setIcon(QIcon(str(resource_root() / "icons" / "pin.svg")))
        self.pin_button.setToolTip("置顶窗口")
        self.pin_button.setAccessibleName("置顶窗口")
        self.pin_button.setCheckable(True)
        self.pin_button.toggled.connect(self._pin)
        head.addWidget(self.pin_button)
        self.back_button = action("×", self.close, "LookupClose")
        self.back_button.setToolTip("关闭词典，回到刚才的位置")
        self.back_button.setAccessibleName("关闭词典")
        self.back_button.setFixedWidth(32)
        head.addWidget(self.back_button)
        layout.addWidget(self.header)
        nav = QHBoxLayout()
        self.mode = QTabBar()
        self.mode.setAccessibleName("查询模式")
        self.mode.setDrawBase(False)
        self.mode.setExpanding(False)
        self.mode.addTab("查词")
        self.mode.addTab("长文翻译")
        nav.addWidget(self.mode)
        nav.addStretch()
        self.triangle = action("单词本", self._toggle_drawer, icon="reading")
        self.triangle.setCheckable(True)
        nav.addWidget(self.triangle)
        layout.addLayout(nav)
        layout.addWidget(line())
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        quick = QWidget()
        self.pages.addWidget(quick)
        box = QVBoxLayout(quick)
        box.setContentsMargins(0, 8, 0, 0)
        box.setSpacing(9)
        self.search_frame = QFrame()
        self.search_frame.setObjectName("LookupSearch")
        search = QHBoxLayout(self.search_frame)
        search.setContentsMargins(9, 1, 4, 1)
        glass = label("Glass")
        glass.setPixmap(navigation_icon("search", "#76807b", 21).pixmap(21, 21))
        search.addWidget(glass)
        self.query = QPlainTextEdit()
        self.query.setObjectName("LookupInput")
        self.query.setAccessibleName("查询内容")
        self.query.setPlaceholderText("输入单词、词组或句子")
        self.query.setTabChangesFocus(True)
        self.query.setFixedHeight(40)
        self.query.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.query.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.query.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.query.viewport().installEventFilter(self)
        search.addWidget(self.query, 1)
        self.lookup_button = action("", self.lookup, "SubmitLookup", icon="enter")
        self.lookup_button.setToolTip("查询 (Enter)")
        self.lookup_button.setAccessibleName("查询")
        self.lookup_button.setFixedWidth(32)
        search.addWidget(self.lookup_button)
        box.addWidget(self.search_frame)
        self.history = QListWidget()
        self.history.setObjectName("LookupHistory")
        self.history.itemClicked.connect(self._repeat)
        self.history.itemActivated.connect(self._repeat)
        self.clear_history = action("清空查询历史", self._clear_history)
        self.clear_history.hide()
        self.history.hide()
        box.addWidget(self.history, 1)
        box.addWidget(self.clear_history, 0, Qt.AlignRight)
        self.quick = QuickResult(self)
        box.addWidget(self.quick, 1)
        self.parallel = ParallelText(self)
        self.pages.addWidget(self.parallel)
        self.status = label("LookupStatus", wrap=True)
        self.status.setTextInteractionFlags(Qt.NoTextInteraction)
        layout.addWidget(self.status)
        self.undo_bar = UndoBar()
        layout.addWidget(self.undo_bar)
        layout.addWidget(line())
        self.actions = QStackedWidget()
        self.actions.setFixedHeight(48)
        layout.addWidget(self.actions)
        group = QWidget()
        self.actions.addWidget(group)
        footer = QHBoxLayout(group)
        footer.setContentsMargins(0, 4, 0, 0)
        self.escape_button = action("Esc 返回", self.go_back)
        footer.addWidget(self.escape_button)
        footer.addStretch(1)
        self.copy_button = action("复制译文", self._copy, "CopyLookup")
        self.save_word_button = action("加入生词", self._save_word, "LookupPrimary")
        self.relearn = action("重新加入复习", self._relearn, "LookupPrimary")
        self.master_button = action("标记为已掌握", self._master, "LookupPrimary")
        for b in (self.copy_button, self.save_word_button, self.relearn, self.master_button):
            footer.addWidget(b)
        group = QWidget()
        self.actions.addWidget(group)
        tools = QHBoxLayout(group)
        tools.setContentsMargins(0, 4, 0, 0)
        self.speech_controls = DictionarySpeech()
        self.speech_controls.set_speed(context.settings_service.get_settings().tts_speed)
        self.speech_controls.play_requested.connect(self._speak)
        self.speech_controls.play_button.setAccessibleName("朗读原文")
        self.speech_controls.play_button.setToolTip("朗读原文")
        self.speech_controls.status_label.hide()
        self.speech_controls.failed.connect(self._read_error)
        self.speech_controls.layout().insertWidget(0, self.speech_controls.play_button)
        self.read_button = action("朗读原文", lambda: self._speak(self.speech_controls.speed_combo.currentData()))
        self.speech_controls.layout().insertWidget(1, self.read_button)
        tools.addWidget(self.speech_controls)
        tools.addStretch(1)
        self.translate_hint = label("LookupColumn", "Ctrl + Enter")
        tools.addWidget(self.translate_hint)
        self.translate_button = action("翻译", self.lookup, "LookupPrimary")
        tools.addWidget(self.translate_button)
        self.translate_key = QShortcut(QKeySequence("Ctrl+Return"), self)
        self.translate_key.activated.connect(self.lookup)
        self.translate_key.setEnabled(False)
        self.grip = QSizeGrip(self)
        self.grip.setFixedSize(16, 16)
        self.grip.setStyleSheet("background:transparent")
        self.mode.currentChanged.connect(self._change_mode)
        for editor in (self.query, self.parallel.editor):
            editor.installEventFilter(self)
            editor.textChanged.connect(self._invalidate)
        self._invalidate()
        self.setFocusProxy(self.query)

    @property
    def input(self):
        return self.parallel.editor if self._active_mode else self.query

    @property
    def output(self):
        return self.parallel if self._active_mode else self.quick

    def saved_sentences(self):
        return {s.generated_text for s in SavedSentenceService(self.context.database).list_sentences()}

    def sync_books(self, catalog, preferred=None):
        self.drawer.sync(catalog, preferred)
        self._sync_status()

    def _layout_key(self):
        return ("long" if self._active_mode else "quick") + ("-books" if not self.drawer.isHidden() else "")

    def _remember(self):
        if self._positioned:
            self.prefs.setValue(self._layout_key(), self.geometry())

    def position_for(self, anchor=None):
        owner = self.parentWidget()
        rect = self.prefs.value(self._layout_key())
        screen = QApplication.screenAt(anchor.center()) if anchor else None
        if not screen and isinstance(rect, QRect):
            screen = QApplication.screenAt(rect.center())
        available = (screen or (owner.screen() if owner else self.screen())).availableGeometry()
        bounds = available.adjusted(5, 5, -5, -5)
        expanded = not self.drawer.isHidden()
        dual = not expanded or bounds.width() >= (812 if self._active_mode else 644)
        self.lookup_pane.setVisible(dual)
        extra = self.drawer.width() if expanded and dual else 0
        min_width = ((560 if self._active_mode else 392) + extra) if dual else self.drawer.width() + 2
        self.setMinimumSize(min(bounds.width(), min_width), min(396, bounds.height()))
        if not isinstance(rect, QRect):
            width = (830 if self._active_mode else 428) + extra
            rect = QRect(0, 0, width, 610 if self._active_mode else 600)
            if owner:
                rect.moveCenter(owner.mapToGlobal(owner.rect().center()))
                rect.moveLeft(owner.mapToGlobal(QPoint(24, 0)).x() if not self._active_mode else rect.x())
            else:
                rect.moveCenter(bounds.center())
            if self._before_expand is not None:
                rect = QRect(self._before_expand)
                rect.setLeft(rect.left() - extra)
        if self._before_expand is not None:
            rect.moveRight(self._before_expand.right())
            rect.moveTop(self._before_expand.top())
            self._before_expand = None
        if not dual:
            rect.setWidth(min_width)
        rect.setWidth(min(bounds.width(), max(min_width, rect.width())))
        rect.setHeight(min(bounds.height(), max(self.minimumHeight(), rect.height())))
        if anchor and rect.intersects(anchor):
            for x, y in ((anchor.left()-rect.width()-12, rect.y()), (anchor.right()+12, rect.y()),
                         (rect.x(), anchor.bottom()+12), (rect.x(), anchor.top()-rect.height()-12)):
                candidate = QRect(x, y, rect.width(), rect.height())
                if bounds.contains(candidate):
                    rect = candidate
                    break
        rect.moveLeft(max(bounds.left(), min(rect.left(), bounds.right()-rect.width()+1)))
        rect.moveTop(max(bounds.top(), min(rect.top(), bounds.bottom()-rect.height()+1)))
        self.layout().activate()
        self.setGeometry(rect)
        self._positioned = True

    def showEvent(self, event):
        if not self._positioned:
            self.position_for()
        super().showEvent(event)

    def _toggle_drawer(self):
        opening = self.drawer.isHidden()
        self._remember()
        if opening:
            if self.drawer.catalog is None:
                from english_typing_trainer.services.word_books import WordBooks
                self.sync_books(WordBooks(self.context))
            self._before_expand = self.geometry()
        self.drawer.setVisible(opening)
        self.triangle.setChecked(opening)
        self.triangle.setToolTip("收起单词本" if opening else "展开单词本")
        self.position_for()
        if opening:
            self.drawer.refresh()
            if not self._active_mode and self._entry():
                self.drawer.select_root(self._entry()["root"])
        if self.lookup_pane.isHidden():
            self.drawer.search.setFocus()
        else:
            self.input.setFocus()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "grip"):
            self.grip.move(self.width()-18, self.height()-18)
            self.grip.raise_()
            self.translate_hint.setVisible(self.lookup_pane.width() >= 540)

    def _entry(self):
        key = self._preview_root or lemma(self._word or self._phrase)
        return self.drawer.catalog.entries.get(key) if key and self.drawer.catalog else None

    def _preview_entry(self, row):
        if self.lookup_pane.isHidden():
            self._toggle_drawer()
        if not self._active_mode and self._preview_root == row["root"] and self._origin == (
                row["selected_sources"][0].text, row["selected_sources"][0].translation):
            return
        self.mode.setCurrentIndex(0)
        self.query.setPlainText(row["display_word"])
        self._preview_root = row["root"]
        source = row["selected_sources"][0]
        term = row["display_word"]
        self._origin = source.text, source.translation
        is_word = self.context.normalization_service.is_valid_word(term)
        self._parts = lookup_segments(term, namespace=WORD_LOOKUP_VERSION) if is_word else lookup_segments(term)
        cached = self.context.translation_service.get(self._parts[0].sentence_hash)
        if cached and cached.status == "completed":
            self._expressions = cached.key_expressions
        self.dictionary_result = self._dictionary_cache.get(term.casefold())
        self._results = [source.meaning or row["meaning_zh"]]
        if is_word:
            self._word = term
        else:
            self._phrase = term
        self.phonetic.setText(row["phonetic"] or "")
        self._render_quick()
        self.status.clear()
        self.query.setFocus()
        self.query.selectAll()

    def _active_sense(self, row):
        if self._origin[0]:
            matches = [s for s in row["senses"] if any(source.text == self._origin[0] for source in s.sources)]
            if len(matches) == 1:
                return matches[0]
            return next((s for s in matches if any(
                (source.text, source.translation) == self._origin for source in s.sources)), None)
        return row["senses"][0] if row["sense_count"] == 1 else None

    def _sync_status(self):
        row = self._entry() if not self._active_mode else None
        sense = self._active_sense(row) if row else None
        mastered = bool(sense and sense.mastered)
        self.membership.setVisible(bool(row))
        self.relearn.setVisible(mastered)
        self.master_button.setVisible(bool(sense and not mastered))
        if row:
            names = "、".join(dict.fromkeys(s.title for s in sense.sources)) if sense else "、".join(row["books"].values())
            self.membership.setText(("已掌握 · " if mastered else "已加入") + names)
            self.membership.setToolTip(names)
            self.save_word_button.setVisible(bool(self._origin[0] and not sense))
            self.drawer.select_root(row["root"])

    def _master(self):
        row = self._entry()
        sense = self._active_sense(row) if row else None
        if sense and not sense.mastered:
            self.mastery.emit(-sense.anchor if row["sense_count"] > 1 else row["id"], True)

    def _relearn(self):
        row = self._entry()
        sense = self._active_sense(row) if row else None
        if sense:
            self.mastery.emit(-sense.anchor if row["sense_count"] > 1 else row["id"], False)
            self.show_save_result("已重新加入复习，原来的来源和记录都保留了。")

    def focus_lookup(self):
        self.mode.setCurrentIndex(0)
        self.query.setFocus()
        self.query.selectAll()

    def query_selection(self, word, sentence, translation="", *, from_long=False):
        self._from_long = from_long
        self.focus_lookup()
        self.query.setPlainText(word)
        self._origin = sentence.strip(), translation.strip()
        self.lookup()

    def _change_mode(self, index):
        if index == self._active_mode:
            return
        self._remember()
        self._generation += 1
        self.stop_reading()
        if self._active_mode:
            self._long_scroll = self.parallel.scroll.verticalScrollBar().value()
        self._snapshots[self._active_mode] = (self._parts, self._results, self._index, self._word,
            self._phrase, self._expressions, self._origin, self._preview_root, self.dictionary_result,
            "按查询键继续，已完成的译文会复用缓存。" if self._busy else self.status.text())
        self._busy = False
        self._active_mode = index
        self.pages.setCurrentIndex(index)
        self.actions.setCurrentIndex(index)
        self.translate_key.setEnabled(bool(index))
        if index:
            self._from_long = False
        if index in self._snapshots:
            (self._parts, self._results, self._index, self._word, self._phrase, self._expressions,
             self._origin, self._preview_root, self.dictionary_result, status) = self._snapshots[index]
            self.status.setText(status)
        else:
            self._invalidate()
            if index and (len(self.query.toPlainText()) > 600 or "\n" in self.query.toPlainText()):
                self.input.setPlainText(self.query.toPlainText())
        if not index:
            self._sync_status()
        self.position_for()
        if index and self.parallel.rows:
            QTimer.singleShot(0, self, self._restore_scroll)
        target = self.input if self.input.isVisible() else self.mode
        target.setFocus()

    def _restore_scroll(self):
        if self._active_mode and self.parallel.rows:
            self.parallel.scroll.verticalScrollBar().setValue(self._long_scroll)

    def go_back(self):
        if self._from_long and not self._active_mode:
            self.mode.setCurrentIndex(1)
        else:
            self.close()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.go_back()
            return
        super().keyPressEvent(event)

    def eventFilter(self, watched, event):
        if not hasattr(self, "query"):
            return super().eventFilter(watched, event)
        if watched is self.header:
            if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                self._drag = event.globalPosition().toPoint() - self.pos()
                return True
            if event.type() == QEvent.MouseMove and self._drag is not None and event.buttons() & Qt.LeftButton:
                self.move(event.globalPosition().toPoint() - self._drag)
                return True
            if event.type() == QEvent.MouseButtonRelease:
                self._drag = None
        if watched is self.query.viewport() and event.type() == QEvent.MouseButtonPress:
            if not self.query.toPlainText().strip() and self._recent:
                self.history.clear()
                self.history.addItems(self._recent)
                self.history.show()
                self.clear_history.show()
                self.quick.hide()
        if watched is self.input and event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                if not self._active_mode or event.modifiers() & (Qt.ControlModifier | Qt.MetaModifier):
                    self.lookup()
                    return True
        return super().eventFilter(watched, event)

    def _clear_history(self):
        self._recent = []
        self.prefs.remove("recent")
        self.history.clear()
        self._clear_result()
        self.query.setFocus()

    def _repeat(self, item):
        if self.history.isHidden():
            return
        word = item.text()
        self.query.setPlainText(word)
        self.lookup()

    def _pin(self, enabled):
        icon = "pin-active.svg" if enabled else "pin.svg"
        self.pin_button.setIcon(QIcon(str(resource_root() / "icons" / icon)))
        label = "取消置顶" if enabled else "置顶窗口"
        self.pin_button.setToolTip(label)
        self.pin_button.setAccessibleName(label)
        # Recreate only the platform window. Reusing the old, deactivated
        # handle after a flag change can leave the visible editor without focus.
        visible = self.isVisible()
        if visible:
            self.hide()
            self.windowHandle().destroy()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        if visible:
            self.show()
            self.activateWindow()
            self.input.setFocus()

    def _invalidate(self, *_args):
        self._generation += 1
        self._busy = False
        self._parts, self._index = [], 0
        self._origin = ("", "")
        self._clear_result()
        self.status.setText("最多 20,000 个字符，提交后逐句翻译。" if self._active_mode
                            else "输入后按 Enter 查询。仅主动查询或朗读时联网。")
        self.stop_reading()

    def _clear_result(self):
        self._preview_root = ""
        self._results = []
        self._expressions = []
        self._word = self._phrase = ""
        self.dictionary_result = None
        if self._active_mode:
            self.parallel.clear()
            return
        self.history.hide()
        self.clear_history.hide()
        self.quick.show()
        self.quick.clear()
        self.master_button.hide()
        self.relearn.hide()
        self.more_button.setChecked(False)
        self.save_word_button.setText("＋ 加入生词")
        self.save_word_button.hide()
        self.copy_button.setText("复制译文")

    def lookup(self):
        if self._busy:
            return
        try:
            text = self.input.toPlainText().strip()
            word = ""
            if not self._active_mode:
                if len(text) > 600:
                    raise ValueError("长文本请切换到「长文翻译」。")
                text = " ".join(text.splitlines())
                normalizer = self.context.normalization_service
                if normalizer.is_valid_word(text):
                    word = normalizer.clean(text)
            if self._active_mode:
                if len(text) > 20000 or not text:
                    raise ValueError("请输入 1 至 20,000 个字符的英文原文。")
                segments = SentenceSegmentationService(600).split(text)
                parts = lookup_segments("\n".join(s.text for s in segments))
            else:
                parts = lookup_segments(word, namespace=WORD_LOOKUP_VERSION) if word else lookup_segments(text)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self._generation += 1
        if self._active_mode:
            self._results, self._expressions = [], []
            self.parallel.begin(parts, self.saved_sentences())
        else:
            self._clear_result()
        self._parts, self._index = parts, 0
        self._busy = True
        self._word = word
        if not word and not self._active_mode:
            term = " ".join(text.split())
            catalog = self.drawer.catalog
            if " " in term and (term.casefold() in PHRASES or (catalog and term.casefold() in catalog.entries)
                                or re.fullmatch(r"[a-zA-Z'’-]+(?: [a-zA-Z'’-]+){1,7}", term)):
                self._phrase = term
        if word or self._phrase:
            entry = word or self._phrase
            self._recent = [entry] + [q for q in self._recent if q.casefold() != entry.casefold()][:11]
            self.prefs.setValue("recent", self._recent)
        if word:
            self.phonetic.show()
            self.quick.term.setText(word)
            self.quick.term.show()
            self.quick.play.show()
            self._lookup_phonetic(word, self._generation)
        if not self._active_mode:
            self._sync_status()
        self._next(self._generation)

    def dictionary_pending(self, word: str) -> bool:
        return self.context.normalization_service.normalize(word) in self._dictionary_requests

    def _lookup_phonetic(self, word, generation):
        key = word.lower()
        if key in self._dictionary_cache:
            self._set_dictionary(self._dictionary_cache[key])
            return
        if key in self._dictionary_requests:
            self._dictionary_requests[key] = generation
            return
        task = VocabularyTask(lambda: FreeDictionaryProvider(timeout=8).lookup(word))
        self._workers.add(task)
        self._dictionary_requests[key] = generation

        def done(result):
            self._workers.discard(task)
            current = self._dictionary_requests.pop(key) == self._generation
            if result is not None:
                self._dictionary_cache[key] = result
            if current:
                if result is not None:
                    self._set_dictionary(result)
                else:
                    self.phonetic.clear()
            # A word saved before its phonetics arrived still needs the result after a switch.
            self.dictionary_ready.emit(word, result)

        task.signals.completed.connect(done)
        task.signals.failed.connect(lambda _error: done(None))
        self.pool.start(task)

    def _set_dictionary(self, result):
        self.dictionary_result = result
        self.phonetic.setText(result.phonetic or "")
        if not self._busy:
            self._render_quick()

    def _next(self, generation):
        if generation != self._generation:
            return
        service = self.context.translation_service
        settings = self.context.settings_service.get_settings()
        while self._index < len(self._parts):
            part = self._parts[self._index]
            cached = service.get(part.sentence_hash)
            if cached and cached.status == "completed":
                self._results.append(cached.chinese_translation)
                self._expressions = cached.key_expressions
                self._index += 1
                continue
            if self._active_mode and self._results:
                self.parallel.update_results(self._results)
            self.status.setText(f"正在翻译 {self._index + 1} / {len(self._parts)}…" if self._active_mode else "正在查询…")
            if part.sentence_hash in self._translation_requests:
                self._translation_requests[part.sentence_hash] = generation
                return
            version = WORD_LOOKUP_VERSION if self._word else PROMPT_VERSION
            try:
                options = {"system_prompt": WORD_LOOKUP_PROMPT} if self._word else {}
                task = "word" if self._word or self._phrase else "daily"
                provider = text_provider(self.context, settings, "bulk" if self._active_mode else task,
                                         DeepSeekTranslationProvider, timeout=8, **options)
                service.recover_interrupted(part.sentence_hash)
                decision = service.prepare(part, provider=provider.name, model=provider.model, retry=bool(cached),
                                           prompt_version=version)
                if not decision.should_request:
                    raise ValueError("该文本正在查询，请稍后重试。")
            except Exception as exc:
                self._busy = False
                self._show_word_fallback()
                self.status.setText(str(exc) if isinstance(exc, (TranslationProviderError, ValueError)) else "无法读取凭据，请在设置中检查 AI 服务密钥。")
                return
            task = TranslationWorker(service, provider, part)
            self._workers.add(task)
            self._translation_requests[part.sentence_hash] = generation
            task.signals.completed.connect(lambda item, result, t=task: self._translated(item, result, t, version))
            task.signals.failed.connect(lambda item, error, t=task: self._failed(item, error, t))
            self.pool.start(task)
            return
        if self._active_mode:
            self.parallel.update_results(self._results)
        else:
            self._render_quick()
        self.status.clear()
        self._busy = False

    def _translated(self, part, result, task, version):
        self._workers.discard(task)
        generation = self._translation_requests.pop(part.sentence_hash)
        self.context.translation_service.complete(part.sentence_hash, result, provider=task.provider.name,
                                                  model=task.provider.model, prompt_version=version)
        if generation != self._generation:
            return
        self._results.append(result.translation)
        self._expressions = result.key_expressions
        self._index += 1
        self._next(generation)

    def _word_result(self):
        return word_lookup(self._results[0] if self._results else "", self._expressions, self.dictionary_result)

    def _show_word_fallback(self):
        if not self._word:
            return
        # An old cached plain translation can still help while the richer service is unavailable.
        old = self.context.translation_service.get(lookup_segments(self._word)[0].sentence_hash)
        if old and old.status == "completed":
            self._results = [old.chinese_translation]
        self._render_quick()

    def _render_quick(self):
        if self._active_mode or not self._parts:
            return
        term = self._word or self._phrase
        whole = not term
        if self._word:
            word = self._word_result()
            meaning, details = word.meaning, word.details
            example, translation = self._origin if self._origin[0] else (word.example, word.example_zh)
            if not meaning and details:
                meaning, details = details[0], details[1:]
            self.copy_button.setText("复制译文" if word.meaning else "复制结果")
            self.save_word_button.setVisible(bool(word.meaning or example or self.dictionary_result))
        else:
            if not self._results:
                return
            meaning = self._results[0]
            example, translation = (self._parts[0].text, meaning) if whole else self._origin
            details = [f"{item['expression']}  ·  {item['meaning']}" for item in self._expressions]
            if self._phrase:
                self.save_word_button.setText("收藏词组")
                self.save_word_button.show()
        pos = self.dictionary_result.primary_part_of_speech if self.dictionary_result else ""
        if self._preview_root:
            entry = self._entry()
            if entry:
                source = next((s for s in entry["sources"] if s.form == term and
                               (s.text, s.translation) == self._origin), None)
                if source:
                    pos, meaning = source.pos, source.meaning
        self.quick.display(term, meaning, pos, example, translation, details, bool(self._origin[0]), whole)
        self._sync_status()

    def _copy(self):
        text = "\n\n".join(self._results) or self.output.toPlainText()
        if text:
            QApplication.clipboard().setText(text)
            self.status.setText("已复制。")

    def _save_word(self):
        row = self._entry()
        if row and (not self._origin[0] or self._active_sense(row)):
            self._sync_status()
            return
        if self._phrase and self._results:
            self.save_word_requested.emit(self._phrase, self._results[0], *self._origin)
        elif self._word:
            word = self._word_result()
            example = self._origin if self._origin[0] else (word.example, word.example_zh)
            self.save_word_requested.emit(self._word, word.meaning, *example)

    def _save_sentence(self):
        if self.quick.example:
            self.save_sentence_requested.emit(self.quick.example, self.quick.example_zh)

    def show_save_result(self, message: str, success: bool = True):
        self.status.setText(message)
        if success and not self._active_mode:
            self.input.setFocus()
            self.input.selectAll()

    def _failed(self, part, error, task):
        self._workers.discard(task)
        generation = self._translation_requests.pop(part.sentence_hash)
        safe = error if isinstance(error, TranslationProviderError) else TranslationProviderError("request", "翻译失败，请重试。")
        self.context.translation_service.fail(part.sentence_hash, safe)
        if generation == self._generation:
            self._busy = False
            self._show_word_fallback()
            self.status.setText(f"{safe} 再点查询可重试，已完成部分会复用缓存。")

    def speak_text(self, text):
        text = text.strip()
        if not text:
            self.status.setText("请先输入英文。")
            return
        self._reading = None
        speed = self.speech_controls.speed_combo.currentData()
        self.speech_requested.emit(text, speed, self.speech_controls)

    def _speak(self, speed):
        if not self._active_mode:
            self.speak_text(self.input.toPlainText())
            return
        if self._reading is not None:
            self.stop_reading()
            return
        try:
            if self.parallel.rows:
                self._queue = [row[1].text() for row in self.parallel.rows]
            else:
                raw = self.input.toPlainText().strip()
                if not raw or len(raw) > 20000:
                    raise ValueError("请输入 1 至 20,000 个字符的英文原文。")
                self._queue = [s.text for s in SentenceSegmentationService(600).split(raw)]
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self._reading = 0
        self.status.clear()
        self.read_button.setText("停止朗读")
        self._play_part()

    def _play_part(self):
        if self._reading is None:
            return
        if self._reading >= len(self._queue):
            self._reset_reader()
            return
        self.parallel.highlight(self._reading, follow=True)
        self.speech_requested.emit(self._queue[self._reading], self.speech_controls.speed_combo.currentData(),
                                   self.speech_controls)

    def read_next(self):
        if self._reading is not None:
            self._reading += 1
            QTimer.singleShot(0, self, self._play_part)

    def _read_error(self, message):
        self._reset_reader()
        self.status.setText(message)

    def _reset_reader(self):
        self._reading = None
        self.read_button.setText("朗读原文")

    def stop_reading(self):
        self._reset_reader()
        self.stop_speech_requested.emit()
        self.speech_controls.set_state("idle")

    def closeEvent(self, event):
        self._remember()
        if not self.drawer.isHidden():
            self._toggle_drawer()
        self.prefs.sync()
        self._generation += 1
        self._from_long = False
        if self._busy:
            self.status.setText("可再次查询，已完成的译文会复用缓存。")
        self._busy = False
        self.stop_reading()
        self.return_requested.emit()
        event.accept()
