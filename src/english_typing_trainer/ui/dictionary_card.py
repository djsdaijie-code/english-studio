from __future__ import annotations

import hashlib
import re

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QComboBox, QHBoxLayout, QLabel, QPlainTextEdit,
    QPushButton, QTextBrowser, QToolButton, QVBoxLayout, QWidget,
)

from english_typing_trainer.models.sentence import ArticleSentence
from english_typing_trainer.services.translation_provider import DeepSeekTranslationProvider, TranslationProviderError
from english_typing_trainer.services.dictionary_provider import FreeDictionaryProvider
from english_typing_trainer.ui.translation_tasks import TranslationWorker
from english_typing_trainer.ui.vocabulary_tasks import VocabularyTask
from english_typing_trainer.ui.speech_controls import SpeechControls
from english_typing_trainer.ui.theme import resource_root


def lookup_segments(text: str) -> list[ArticleSentence]:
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
            key = hashlib.sha256(("dictionary-card-v1:" + chunk).encode("utf-8")).hexdigest()
            chunks.append(ArticleSentence(None, None, None, len(chunks), chunk, chunk, key, 0, len(chunk)))
    return chunks


class DictionaryCard(QWidget):
    return_requested = Signal()
    speech_requested = Signal(str, float, object)
    stop_speech_requested = Signal()

    def __init__(self, context, pool, parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.context, self.pool = context, pool
        self.setWindowTitle("拾句 · 随手词典")
        self.resize(440, 570)
        self.setMinimumSize(360, 420)
        self._generation = 0
        self._workers = set()
        self._dictionary_cache = {}
        self._parts = []
        self._results = []
        self._index = 0
        self._busy = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        header = QHBoxLayout()
        title = QLabel("随手词典")
        title.setProperty("role", "page-title")
        title.setStyleSheet("font-size: 18px; font-weight: 650;")
        header.addWidget(title)
        header.addStretch()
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
            QToolButton:focus { border-color: #5594f5; }
        """)
        self.pin_button.setCheckable(True)
        self.pin_button.toggled.connect(self._pin)
        header.addWidget(self.pin_button)
        self.back_button = QPushButton("返回主窗口")
        self.back_button.clicked.connect(self.close)
        header.addWidget(self.back_button)
        layout.addLayout(header)
        self.mode = QComboBox()
        self.mode.addItems(["单词 / 句子", "段落 / 文章翻译"])
        self.mode.currentIndexChanged.connect(self._invalidate)
        layout.addWidget(self.mode)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("粘贴英文后按 Enter 查询\n段落模式：Ctrl+Enter 翻译，Enter 换行")
        self.input.setMinimumHeight(90)
        self.input.setMaximumHeight(110)
        self.input.installEventFilter(self)
        self.input.textChanged.connect(self._invalidate)
        layout.addWidget(self.input)
        actions = QHBoxLayout()
        self.lookup_button = QPushButton("查询 / 翻译")
        self.lookup_button.setProperty("variant", "primary")
        self.lookup_button.clicked.connect(self.lookup)
        actions.addWidget(self.lookup_button)
        self.speech_controls = SpeechControls()
        self.speech_controls.set_speed(context.settings_service.get_settings().tts_speed)
        self.speech_controls.play_requested.connect(self._speak)
        actions.addWidget(self.speech_controls)
        layout.addLayout(actions)
        self.phonetic = QLabel("")
        self.phonetic.setWordWrap(True)
        layout.addWidget(self.phonetic)
        self.output = QTextBrowser()
        self.output.setMinimumHeight(140)
        self.output.setOpenExternalLinks(False)
        self.output.setStyleSheet("font-size: 19px;")
        layout.addWidget(self.output, 1)
        self.status = QLabel("主动提交后才联网；复用设置中的 DeepSeek / MiniMax Key。")
        self.status.setWordWrap(True)
        self.status.setProperty("role", "subtitle")
        layout.addWidget(self.status)
        self.copy_button = QPushButton("复制译文")
        self.copy_button.clicked.connect(lambda: QApplication.clipboard().setText(self.output.toPlainText()))
        layout.addWidget(self.copy_button)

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
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        self.show()
        self.input.setFocus()

    def _invalidate(self, *_args):
        self._generation += 1
        self._busy = False
        self.output.clear()
        self.phonetic.clear()
        self.status.setText("单词/句子按 Enter 查询；段落按 Ctrl+Enter 翻译。")
        self.stop_speech_requested.emit()
        self.speech_controls.set_state("idle")

    def lookup(self):
        if self._busy:
            return
        try:
            parts = lookup_segments(self.input.toPlainText())
            if self.mode.currentIndex() == 0 and len(self.input.toPlainText().strip()) > 600:
                raise ValueError("长文本请切换到「段落 / 文章翻译」。")
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self._generation += 1
        self._parts, self._results, self._index = parts, [], 0
        self._busy = True
        self.output.clear()
        self.phonetic.clear()
        word = self.input.toPlainText().strip()
        if re.fullmatch(r"[A-Za-z]+(?:['-][A-Za-z]+)*", word):
            self._lookup_phonetic(word, self._generation)
        self._next(self._generation)

    def _lookup_phonetic(self, word, generation):
        if word.lower() in self._dictionary_cache:
            self.phonetic.setText(self._dictionary_cache[word.lower()])
            return
        task = VocabularyTask(lambda: FreeDictionaryProvider(timeout=8).lookup(word))
        self._workers.add(task)
        def done(result):
            self._workers.discard(task)
            self._dictionary_cache[word.lower()] = result.phonetic or "词典暂无音标，可点击朗读。"
            if generation == self._generation:
                self.phonetic.setText(self._dictionary_cache[word.lower()])
        def failed(_error):
            self._workers.discard(task)
            if generation == self._generation:
                self.phonetic.setText("音标暂不可用，可重试查询或点击朗读。")
        task.signals.completed.connect(done)
        task.signals.failed.connect(failed)
        self.pool.start(task)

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
                self._index += 1
                continue
            try:
                provider = DeepSeekTranslationProvider(self.context.credential_store.get() or "", model=settings.translation_model, timeout=8)
                service.recover_interrupted(part.sentence_hash)
                decision = service.prepare(part, provider=provider.name, model=provider.model, retry=bool(cached))
                if not decision.should_request:
                    raise ValueError("该文本正在查询，请稍后重试。")
            except Exception as exc:
                self._busy = False
                self.status.setText(str(exc) if isinstance(exc, (TranslationProviderError, ValueError)) else "无法读取凭据，请在设置中检查 DeepSeek Key。")
                return
            task = TranslationWorker(service, provider, part)
            self._workers.add(task)
            self.status.setText(f"正在翻译 {self._index + 1} / {len(self._parts)}…")
            task.signals.completed.connect(lambda item, result, t=task, g=generation, p=provider: self._translated(item, result, t, g, p))
            task.signals.failed.connect(lambda item, error, t=task, g=generation: self._failed(item, error, t, g))
            self.pool.start(task)
            return
        self.output.setPlainText("\n\n".join(self._results))
        self.status.setText("已完成 · 译文已缓存；可复制译文或点击朗读。")
        self._busy = False

    def _translated(self, part, result, task, generation, provider):
        self._workers.discard(task)
        self.context.translation_service.complete(part.sentence_hash, result, provider=provider.name, model=provider.model)
        if generation != self._generation:
            return
        self._results.append(result.translation)
        self.output.setPlainText("\n\n".join(self._results))
        self._index += 1
        self._next(generation)

    def _failed(self, part, error, task, generation):
        self._workers.discard(task)
        safe = error if isinstance(error, TranslationProviderError) else TranslationProviderError("request", "翻译失败，请重试。")
        self.context.translation_service.fail(part.sentence_hash, safe)
        if generation == self._generation:
            self._busy = False
            self.status.setText(f"{safe} 再点查询可重试，已完成部分会复用缓存。")

    def _speak(self, speed):
        text = self.input.toPlainText().strip()
        if not text or len(text) > 600:
            self.status.setText("请粘贴不超过 600 字符的单词或句子后朗读。")
            return
        self.speech_requested.emit(text, speed, self.speech_controls)

    def closeEvent(self, event):
        self._generation += 1
        if self._busy:
            self.status.setText("可再次查询，已完成的译文会复用缓存。")
        self._busy = False
        self.stop_speech_requested.emit()
        self.speech_controls.set_state("idle")
        self.return_requested.emit()
        event.accept()
