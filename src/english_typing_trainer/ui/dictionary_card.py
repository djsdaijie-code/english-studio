from __future__ import annotations

import hashlib
from html import escape

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QPlainTextEdit, QTabBar,
    QPushButton, QTextBrowser, QToolButton, QVBoxLayout, QWidget,
)

from english_typing_trainer.models.sentence import ArticleSentence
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
from english_typing_trainer.ui.book_widgets import source_html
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


class DictionaryCard(QWidget):
    return_requested = Signal()
    speech_requested = Signal(str, float, object)
    stop_speech_requested = Signal()
    save_word_requested = Signal(str, str, str, str)
    save_sentence_requested = Signal(str, str)
    dictionary_ready = Signal(str, object)
    mastery = Signal(int, bool)

    def __init__(self, context, pool, parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.context, self.pool = context, pool
        self.setWindowTitle("拾句 · 随手词典")
        self.resize(440, 570)
        self.setMinimumSize(360, 420)
        self._generation = 0
        self._workers = set()
        self._dictionary_cache = {}
        # Each in-flight request belongs to the latest explicit submission for its key.
        # Editing or closing invalidates the display, but leaves the job available for reuse.
        self._dictionary_requests: dict[str, int] = {}
        self._translation_requests: dict[str, int] = {}
        self.dictionary_result: DictionaryResult | None = None
        self._word = ""
        self._phrase = ""
        self._expressions = []
        self._drafts = ["", ""]
        self._active_mode = 0
        self._parts = []
        self._results = []
        self._index = 0
        self._busy = False
        shell = QHBoxLayout(self)
        shell.setContentsMargins(4, 4, 4, 4)
        shell.setSpacing(2)
        self.drawer = BookDrawer()
        self.drawer.hide()
        self.drawer.mastery.connect(self.mastery)
        self.drawer.preview.connect(self._preview_entry)
        shell.addWidget(self.drawer)
        self.triangle = QToolButton()
        self.triangle.setFixedSize(23, 42)
        self.triangle.setFocusPolicy(Qt.NoFocus)
        self.triangle.setArrowType(Qt.LeftArrow)
        self.triangle.setToolTip("展开单词本")
        self.triangle.setAccessibleName("展开单词本")
        self.triangle.setStyleSheet("QToolButton{background:#dff6e9;color:#0b6623;padding:0;border-radius:6px;}")
        self.triangle.clicked.connect(self._toggle_drawer)
        shell.addWidget(self.triangle,0,Qt.AlignTop)
        pane = self.lookup_pane = QWidget()
        shell.addWidget(pane, 1)
        self._preview_root = ""
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(7, 10, 10, 10)
        layout.setSpacing(10)
        header = QHBoxLayout()
        title = self.lookup_title = QLabel("随手词典")
        title.setProperty("role", "page-title")
        title.setStyleSheet("font-size: 18px; font-weight: 650;")
        header.addWidget(title)
        header.addStretch()
        self.mode = QTabBar()
        self.mode.setAccessibleName("查询模式")
        self.mode.setDrawBase(False)
        self.mode.setExpanding(False)
        self.mode.addTab("查词")
        self.mode.addTab("长文翻译")
        self.mode.setStyleSheet(
            "QTabBar::tab {font-size: 14px; min-height: 32px; padding: 0 7px; border-radius: 8px;}"
            "QTabBar::tab:selected {color: white; background: #0b6623;}"
            "QTabBar::tab:!selected:hover {background: rgba(100, 140, 190, 28);}"
        )
        self.mode.currentChanged.connect(self._change_mode)
        header.addWidget(self.mode)
        self.pin_button = QToolButton()
        self.pin_button.setObjectName("DictionaryPinButton")
        self.pin_button.setFixedSize(36, 36)
        self.pin_button.setIconSize(QSize(22, 22))
        self.pin_button.setIcon(QIcon(str(resource_root() / "icons" / "pin.svg")))
        self.pin_button.setToolTip("置顶窗口")
        self.pin_button.setAccessibleName("置顶窗口")
        self.pin_button.setStyleSheet("""
            QToolButton { border: 1px solid transparent; border-radius: 9px; padding: 0; }
            QToolButton:hover { background: rgba(100, 140, 190, 22); }
            QToolButton:checked { background: rgba(85, 148, 245, 30); border-color: rgba(85, 148, 245, 90); }
            QToolButton:focus { border-color: #00a86b; }
        """)
        self.pin_button.setCheckable(True)
        self.pin_button.toggled.connect(self._pin)
        header.addWidget(self.pin_button)
        self.back_button = QPushButton("返回 Esc")
        self.back_button.setToolTip("关闭词典，回到刚才的位置")
        self.back_button.setStyleSheet("font-size: 14px; min-height: 32px; padding: 0 8px;")
        self.back_button.clicked.connect(self.close)
        header.addWidget(self.back_button)
        layout.addLayout(header)
        self.input = QPlainTextEdit()
        self.input.setAccessibleName("查询内容")
        self.input.setTabChangesFocus(True)
        self.input.setStyleSheet("font-size: 18px;")
        self.input.installEventFilter(self)
        self.input.textChanged.connect(self._invalidate)
        layout.addWidget(self.input)
        actions = QHBoxLayout()
        self.lookup_button = QPushButton()
        self.lookup_button.setProperty("variant", "primary")
        self.lookup_button.clicked.connect(self.lookup)
        actions.addWidget(self.lookup_button)
        self.speech_controls = SpeechControls()
        self.speech_controls.play_button.setAccessibleName("朗读输入的英文")
        self.speech_controls.status_label.setWordWrap(True)
        self.speech_controls.set_speed(context.settings_service.get_settings().tts_speed)
        self.speech_controls.play_requested.connect(self._speak)
        actions.addWidget(self.speech_controls)
        layout.addLayout(actions)
        information = QHBoxLayout()
        self.phonetic = QLabel()
        self.phonetic.setTextFormat(Qt.TextFormat.PlainText)
        self.phonetic.setWordWrap(True)
        self.phonetic.setProperty("role", "subtitle")
        information.addWidget(self.phonetic, 1)
        self.more_button = QPushButton()
        self.more_button.setObjectName("CourseLink")
        self.more_button.setCheckable(True)
        self.more_button.clicked.connect(self._render_quick)
        information.addWidget(self.more_button)
        layout.addLayout(information)
        self.output = QTextBrowser()
        self.output.setMinimumHeight(108)
        self.output.setAccessibleName("查询结果")
        self.output.setPlaceholderText("查询结果")
        self.output.setOpenLinks(False)
        self.output.setOpenExternalLinks(False)
        self.output.setStyleSheet("font-size: 19px;")
        layout.addWidget(self.output, 1)
        self.membership = QLabel()
        self.membership.setTextFormat(Qt.PlainText)
        self.membership.setWordWrap(True)
        self.membership.setProperty("role", "subtitle")
        self.membership.hide()
        layout.addWidget(self.membership)
        self.relearn = QPushButton("重新加入复习")
        self.relearn.setProperty("variant", "primary")
        self.relearn.hide()
        self.relearn.clicked.connect(self._relearn)
        layout.addWidget(self.relearn)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setProperty("role", "subtitle")
        self.status.setStyleSheet("font-size: 13px;")
        layout.addWidget(self.status)
        footer = QHBoxLayout()
        self.save_word_button = QPushButton("加入生词")
        self.save_word_button.clicked.connect(self._save_word)
        self.save_sentence_button = QPushButton("收藏整句")
        self.save_sentence_button.clicked.connect(self._save_sentence)
        for button in (self.save_word_button, self.save_sentence_button):
            button.setProperty("variant", "home-outline")
            footer.addWidget(button)
        footer.addStretch()
        self.copy_button = QPushButton("复制译文")
        self.copy_button.clicked.connect(self._copy)
        footer.addWidget(self.copy_button)
        for button in (self.save_word_button, self.save_sentence_button, self.copy_button):
            button.setStyleSheet("font-size: 14px; min-height: 34px; padding: 0 10px;")
        layout.addLayout(footer)
        self._change_mode(0)
        self.setFocusProxy(self.input)

    def sync_books(self, catalog, preferred=None):
        self.drawer.sync(catalog, preferred)
        self._sync_status()

    def _toggle_drawer(self):
        opening = self.drawer.isHidden()
        if opening and self.drawer.catalog is None:
            from english_typing_trainer.services.word_books import WordBooks
            self.sync_books(WordBooks(self.context))
        screen = self.screen().availableGeometry()
        rect = self.geometry()
        if opening:
            self._compact_width = self.width()
            self._compact_x = rect.x()
            self.drawer.show()
            self.drawer.refresh()
            # Very small screens can only accommodate one pane. Selecting a
            # word returns to its local preview, without dismissing the card.
            self.lookup_pane.setVisible(screen.width() >= 658)
            self.setMinimumWidth(644 if not self.lookup_pane.isHidden() else 360)
            new_width = min(screen.width() - 16, self._compact_width + self.drawer.width() + 2)
            x = max(screen.left()+4, rect.right() + 1 - new_width)
        else:
            self.drawer.hide()
            self.lookup_pane.show()
            self.setMinimumWidth(360)
            new_width = self._compact_width
            x = min(screen.right()-new_width, max(screen.left(), self._compact_x))
        self.layout().activate()
        height = min(rect.height(), max(420, screen.height() - 40))
        self.setGeometry(x, max(screen.top()+4, min(rect.y(), screen.bottom()-height)), new_width, height)
        self.triangle.setArrowType(Qt.RightArrow if opening else Qt.LeftArrow)
        self.triangle.setToolTip("收起单词本" if opening else "展开单词本")
        self.triangle.setAccessibleName(self.triangle.toolTip())
        if self.lookup_pane.isHidden():
            self.drawer.search.setFocus()
        else:
            self.input.setFocus()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "lookup_title"):
            self.lookup_title.setVisible(self.width() - (0 if self.drawer.isHidden() else self.drawer.width()) >= 396)

    def _preview_entry(self, row):
        if self.lookup_pane.isHidden():
            self._toggle_drawer()
        self.mode.setCurrentIndex(0)
        self.input.setPlainText(row["display_word"])
        self._preview_root = row["root"]
        source = row["selected_sources"][0]
        self.output.setHtml(f"<p style='font-size:22px'><b>{escape(row['meaning_zh'] or row['display_word'])}</b></p>"
                            + source_html(row,source))
        self.phonetic.setText(row["phonetic"] or "")
        self.phonetic.setVisible(bool(row["phonetic"]))
        self.status.setText("本地记录 · 按 Enter 可联网查询")
        self._sync_status()
        self.input.setFocus()
        self.input.selectAll()

    def _sync_status(self):
        row = self.drawer.catalog.entries.get(self._preview_root or lemma(self._word or self._phrase)) if self.drawer.catalog else None
        self.membership.setVisible(bool(row))
        mastered = bool(row and row["status"] == "mastered")
        self.relearn.setVisible(mastered)
        if row:
            titles = list(row["books"].values())
            names = "、".join(titles)
            label = f"已掌握 · 已同步至 {len(titles)} 个单词本" if mastered else "已收录"
            self.membership.setText(label + "　" + (names if len(names) <= 48 else names[:46] + "…"))
            self.membership.setToolTip(names)
            if mastered or "daily" in row["books"]:
                self.save_word_button.hide()
            elif not self._preview_root and self._results:
                self.save_word_button.show()

    def _relearn(self):
        row = self.drawer.catalog.entries.get(self._preview_root or lemma(self._word or self._phrase))
        if row:
            self.mastery.emit(row["id"], False)
            self.show_save_result("已重新加入复习，原来的来源和记录都保留了。")

    def focus_lookup(self):
        self.mode.setCurrentIndex(0)
        self.input.setFocus()
        self.input.selectAll()

    def _change_mode(self, index):
        previous = self.input.toPlainText()
        self._drafts[self._active_mode] = previous
        self._active_mode = index
        if index and not self._drafts[index] and (len(previous) > 600 or "\n" in previous):
            self._drafts[index] = previous
        self.input.setFixedHeight(104 if index else 70)
        self.input.setPlaceholderText("粘贴英文段落，Ctrl + Enter 翻译" if index else "输入英文单词或句子，按 Enter 查询")
        self.lookup_button.setText("翻译" if index else "查询")
        self.input.setPlainText(self._drafts[index])
        self.input.setFocus()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.input and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if self.mode.currentIndex() == 0 or event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
                    self.lookup()
                    return True
        return super().eventFilter(watched, event)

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
        self._parts = []
        self._clear_result()
        self.status.setText(
            "Enter 换行，Ctrl + Enter 提交。最多 20,000 个字符。" if self._active_mode
            else "仅在主动查询或朗读时联网。"
        )
        self.stop_speech_requested.emit()
        self.speech_controls.set_state("idle")

    def _clear_result(self):
        self._preview_root = ""
        self.membership.hide()
        self.relearn.hide()
        self._results = []
        self._expressions = []
        self._word = self._phrase = ""
        self.save_word_button.setText("加入生词")
        self.dictionary_result = None
        self.output.clear()
        self.phonetic.clear()
        self.phonetic.hide()
        self.more_button.setChecked(False)
        self.more_button.hide()
        self.save_word_button.hide()
        self.save_sentence_button.hide()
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
            parts = lookup_segments(word, namespace=WORD_LOOKUP_VERSION) if word else lookup_segments(text)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self._generation += 1
        self._clear_result()
        self._parts, self._index = parts, 0
        self._busy = True
        self._word = word
        if not word and not self._active_mode:
            term = " ".join(text.split()).casefold()
            catalog = self.drawer.catalog
            if " " in term and (term in PHRASES or (catalog and term in catalog.entries)):
                self._phrase = " ".join(text.split())
        if word:
            self.phonetic.show()
            self._lookup_phonetic(word, self._generation)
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
                    self.phonetic.setText("音标暂不可用，可重试查询或点击朗读。")
            # A word saved before its phonetics arrived still needs the result after a switch.
            self.dictionary_ready.emit(word, result)

        task.signals.completed.connect(done)
        task.signals.failed.connect(lambda _error: done(None))
        self.pool.start(task)

    def _set_dictionary(self, result):
        self.dictionary_result = result
        self.phonetic.setText(result.phonetic or "词典暂无音标，可点击朗读。")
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
                self.output.setPlainText("\n\n".join(self._results))
            self.status.setText(f"正在翻译 {self._index + 1} / {len(self._parts)}…" if self._active_mode else "正在查询…")
            if part.sentence_hash in self._translation_requests:
                self._translation_requests[part.sentence_hash] = generation
                return
            version = WORD_LOOKUP_VERSION if self._word else PROMPT_VERSION
            try:
                options = {"system_prompt": WORD_LOOKUP_PROMPT} if self._word else {}
                provider = DeepSeekTranslationProvider(self.context.credential_store.get() or "",
                                                       model=settings.translation_model, timeout=8, **options)
                service.recover_interrupted(part.sentence_hash)
                decision = service.prepare(part, provider=provider.name, model=provider.model, retry=bool(cached),
                                           prompt_version=version)
                if not decision.should_request:
                    raise ValueError("该文本正在查询，请稍后重试。")
            except Exception as exc:
                self._busy = False
                self._show_word_fallback()
                self.status.setText(str(exc) if isinstance(exc, (TranslationProviderError, ValueError)) else "无法读取凭据，请在设置中检查 DeepSeek Key。")
                return
            task = TranslationWorker(service, provider, part)
            self._workers.add(task)
            self._translation_requests[part.sentence_hash] = generation
            task.signals.completed.connect(lambda item, result, t=task: self._translated(item, result, t, version))
            task.signals.failed.connect(lambda item, error, t=task: self._failed(item, error, t))
            self.pool.start(task)
            return
        if self._active_mode:
            self.output.setPlainText("\n\n".join(self._results))
        else:
            self._render_quick()
        self.status.setText("已缓存译文。按 Esc 返回。")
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
        body = []
        if self._word:
            word = self._word_result()
            if word.meaning:
                body.append(f'<p style="font-size:23px"><b>{escape(word.meaning)}</b></p>')
            if word.example:
                body.append(f'<p style="font-size:14px">例句</p><p>{escape(word.example)}</p>')
                if word.example_zh:
                    body.append(f'<p style="font-size:16px">{escape(word.example_zh)}</p>')
            details = word.details
            if not word.meaning and details:
                body.insert(0, f"<p>{escape(details[0])}</p>")
                details = details[1:]
            self.copy_button.setText("复制译文" if word.meaning else "复制结果")
            self.save_word_button.setVisible(bool(word.meaning or word.example or self.dictionary_result))
            self.save_sentence_button.setVisible(bool(word.example))
            self.save_sentence_button.setText("收藏例句")
        else:
            if not self._results:
                return
            body.append(f"<p>{escape(self._results[0])}</p>")
            details = [f"{item['expression']}  ·  {item['meaning']}" for item in self._expressions]
            if self._phrase:
                self.save_word_button.setText("收藏词组")
                self.save_word_button.show()
            self.save_sentence_button.show()
            self.save_sentence_button.setText("收藏整句")
        expanded = self.more_button.isChecked()
        self.more_button.setVisible(bool(details))
        self.more_button.setText("收起" if expanded else ("更多释义" if self._word else "重点表达"))
        if expanded:
            body.extend(f'<p style="font-size:16px">{escape(line)}</p>' for line in details)
        self.output.setHtml("".join(body))
        self._sync_status()

    def _copy(self):
        text = "\n\n".join(self._results) or self.output.toPlainText()
        if text:
            QApplication.clipboard().setText(text)
            self.status.setText("已复制。")

    def _save_word(self):
        if self._phrase and self._results:
            self.save_word_requested.emit(self._phrase, self._results[0], "", "")
        elif self._word:
            word = self._word_result()
            self.save_word_requested.emit(self._word, word.meaning, word.example, word.example_zh)

    def _save_sentence(self):
        if self._word:
            word = self._word_result()
            if word.example:
                self.save_sentence_requested.emit(word.example, word.example_zh)
        elif not self._active_mode and self._results:
            self.save_sentence_requested.emit(self._parts[0].text, self._results[0])

    def show_save_result(self, message: str, success: bool = True):
        self.status.setText(message)
        if success:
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

    def _speak(self, speed):
        text = self.input.toPlainText().strip()
        if not text or len(text) > 600:
            self.status.setText("请粘贴不超过 600 字符的单词或句子后朗读。")
            return
        self.speech_requested.emit(text, speed, self.speech_controls)

    def closeEvent(self, event):
        if not self.drawer.isHidden():
            self._toggle_drawer()
        self._generation += 1
        if self._busy:
            self.status.setText("可再次查询，已完成的译文会复用缓存。")
        self._busy = False
        self.stop_speech_requested.emit()
        self.speech_controls.set_state("idle")
        self.return_requested.emit()
        event.accept()
