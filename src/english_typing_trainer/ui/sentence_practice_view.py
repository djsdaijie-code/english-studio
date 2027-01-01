from __future__ import annotations

from dataclasses import replace
import sqlite3

from PySide6.QtCore import QEvent, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QKeyEvent,
    QKeySequence,
    QPainter,
    QPixmap,
    QTextCharFormat,
    QTextCursor,
    QTextOption,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QScrollArea, QSizePolicy, QSplitter, QTextBrowser, QTextEdit, QVBoxLayout, QWidget,
)

from english_typing_trainer.models.practice import PracticeMaterial
from english_typing_trainer.models.sentence import ArticleSentence, SentenceTranslation
from english_typing_trainer.models.settings import AppSettings
from english_typing_trainer.courses.models import CourseVisualPrompt
from english_typing_trainer.services.sentence_learning import SentenceLearningSession, SentenceLearningState
from english_typing_trainer.statistics.metrics import calculate_cpm, calculate_wpm
from english_typing_trainer.typing_engine.session import SessionSnapshot, TypingSession
from english_typing_trainer.ui.theme import resource_root
from english_typing_trainer.ui.study_notebook import StudyNotebook
from english_typing_trainer.ui.listening_panel import ListeningPanel
from english_typing_trainer.ui.shadow_tracks import SentenceSteps, button, group, icon, strip
from english_typing_trainer.ui.writing_panel import WritingPanel
from english_typing_trainer.ui.lesson_notes import NotePanel
from english_typing_trainer.ui.review_widgets import ExplanationText, ExplainSwitch, ReviewIcon, smooth_font
from english_typing_trainer.ui.word_review import WordReview
from english_typing_trainer.ui.practice_view import FocusTextBrowser, PracticeInputEdit, input_clock_hint


class SentencePracticeView(QWidget):
    _STATE_HINTS = {
        SentenceLearningState.WAITING_FIRST_INPUT: "输入第一个字符后开始计时",
        SentenceLearningState.TYPING: "正在计时。",
        SentenceLearningState.IDLE_PAUSED: "计时已暂停，阅读时间不计入速度。继续输入即可恢复。",
        SentenceLearningState.MANUAL_PAUSED: "练习已暂停，按 Esc 继续",
        SentenceLearningState.LEARNING_PAUSED: "有效计时已暂停，请阅读翻译。按 Space 重听，按 Enter 进入下一句",
        SentenceLearningState.COMPLETED: "本段练习已完成",
    }

    back_requested = Signal()
    session_completed = Signal(object)
    attempt_completed = Signal(object)
    translation_requested = Signal(object, bool)
    note_requested = Signal(object, str)
    edit_translation_requested = Signal(object)
    translate_article_requested = Signal()
    speech_requested = Signal(str, float, object)
    speed_selected = Signal(float)
    speech_sentence_changed = Signal(str)
    content_preparation_requested = Signal(object, float)
    word_collection_requested = Signal(str, int, int)
    learning_activity = Signal(str)
    learning_paused = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.material: PracticeMaterial | None = None
        self.sentences: list[ArticleSentence] = []
        self.learning: SentenceLearningSession | None = None
        self._lookup_active = False
        self._displayed_state: SentenceLearningState | None = None
        self.session: TypingSession | None = None
        self._font_size = 22
        self._emitted_attempts = 0
        self._course_mode = False
        self.note_model = ""
        self._course_translations: tuple[str, ...] = ()
        self._course_core_words: tuple[tuple[str, ...], ...] = ()
        self._course_core_patterns: tuple[tuple[str, ...], ...] = ()
        self._course_visual_prompts: tuple[CourseVisualPrompt | None, ...] = ()
        self._auto_read_sentence_index = -1
        self.preferred_speed: float | None = None
        self._prepared_sentence_index = -1
        self._section_start_offset = 0
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._update_stats)
        self.review_indices: set[int] = set()
        self._live_stats = True
        self._typing_home = None
        self._extra_typing = {}
        self._build_ui()
        self.notebook.editor.entered.connect(self.learning_paused.emit)
        self.input_edit.focus_left.connect(self._suspend_input)
        for widget in self.findChildren(QWidget):
            if not self.notebook.isAncestorOf(widget):
                widget.installEventFilter(self)
        self.notebook.editor.installEventFilter(self)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 12, 20, 14)
        layout.setSpacing(8)
        top = QHBoxLayout()
        self.back_button = QPushButton("返回"); self.back_button.setProperty("variant", "ghost")
        self.back_button.clicked.connect(self.back_requested.emit)
        self.title_label = QLabel("逐句学习"); self.title_label.setProperty("role", "page-title")
        self.title_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.sentence_label = QLabel("第 0 / 0 句"); self.sentence_label.setProperty("role", "subtitle")
        self.steps = SentenceSteps()
        self.progress_label = QLabel("进度 0 / 0"); self.progress_label.setProperty("role", "subtitle")
        self.pause_button = QPushButton("暂停"); self.pause_button.clicked.connect(self._toggle_pause)
        self.end_button = QPushButton("结束"); self.end_button.setProperty("variant", "danger"); self.end_button.clicked.connect(self.back_requested.emit)
        self.draft_button = QPushButton("草稿本  Tab")
        self.draft_button.setIcon(icon("book"))
        self.draft_button.clicked.connect(self._toggle_draft)
        self.draft_button.hide()
        for widget, stretch in ((self.back_button, 0), (self.title_label, 1), (self.sentence_label, 0), (self.steps, 0), (self.progress_label, 0), (self.draft_button, 0), (self.pause_button, 0), (self.end_button, 0)):
            top.addWidget(widget, stretch=stretch)
        layout.addLayout(top)

        self.stats_frame = QFrame()
        self.stats_frame.setObjectName("Card")
        row = QHBoxLayout(self.stats_frame); row.setContentsMargins(16, 8, 16, 8); row.setSpacing(28)
        self.wpm_value = self._stat(row, "WPM")
        self.cpm_value = self._stat(row, "CPM")
        self.accuracy_value = self._stat(row, "正确率")
        self.errors_value = self._stat(row, "错误数")
        self.active_value = self._stat(row, "有效输入")
        row.addStretch(1); layout.addWidget(self.stats_frame)
        self.state_label = QLabel(); self.state_label.setProperty("role", "subtitle"); self.state_label.setWordWrap(True); layout.addWidget(self.state_label)

        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setChildrenCollapsible(False); self.main_splitter.setHandleWidth(10)
        self.main_splitter.addWidget(self._build_practice_panel())
        self.notebook = StudyNotebook(self.input_edit)
        self.main_splitter.addWidget(self.notebook)
        self.main_splitter.setStretchFactor(0, 3); self.main_splitter.setStretchFactor(1, 2)
        self.main_splitter.setSizes([800, 500])
        layout.insertWidget(1, self.main_splitter, stretch=1)
        self.shortcuts = QLabel()
        self.shortcuts.setProperty("role", "subtitle")
        self.shortcuts.setAlignment(Qt.AlignCenter)
        self.shortcuts.hide()
        layout.addWidget(self.shortcuts)

    def _build_practice_panel(self) -> QWidget:
        panel = QWidget(); panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(panel); layout.setContentsMargins(0, 0, 0, 0); layout.setSpacing(12)
        source = QFrame(); source.setObjectName("PracticeSourceCard"); source.setMinimumHeight(180)
        source_layout = QVBoxLayout(source); source_layout.setContentsMargins(20, 16, 20, 18)
        source_heading = QHBoxLayout(); self.source_title = QLabel("当前句原文"); self.source_title.setProperty("role", "section-title")
        from english_typing_trainer.ui.speech_controls import SpeechControls

        self.speech_controls = SpeechControls(quick_speed=True)
        self.speech_controls.play_requested.connect(self._request_speech)
        self.speech_controls.speed_buttons.activated.connect(self._select_speed)
        self.source_title.setFont(smooth_font(self.source_title.font()))
        source_heading.addWidget(self.source_title)
        source_heading.addStretch(1)
        source_heading.addWidget(self.speech_controls)
        self.writing = WritingPanel()
        self.writing.position_changed.connect(self._writing_position)
        self.writing.comparison_changed.connect(self._writing_shortcuts)
        self.writing.explain.connect(lambda i: self.note_requested.emit(self.sentences[i], self.note_model))
        self.return_typing = button("逐句跟打", self._to_typing, symbol="keyboard")
        self.write_button = button("看中写英", self._enter_writing, symbol="pencil")
        self.listen_button = button("听说练习", lambda: self._listen("speak"), symbol="headset")
        self.modes = group(self.return_typing, self.write_button, self.listen_button)
        self.modes.setFixedHeight(46)
        self.resume_typing = button("", self._restore_course_typing, symbol="again")
        self.resume_typing.hide()
        self.modebar = strip(self.modes, self.resume_typing, None, self.writing.tools)
        self.modebar.hide()
        layout.addWidget(self.modebar)
        self.write_scroll = QScrollArea()
        self.write_scroll.setFrameShape(QFrame.NoFrame)
        self.write_scroll.setWidgetResizable(True)
        self.write_scroll.setWidget(self.writing)
        self.write_scroll.hide()
        layout.addWidget(self.write_scroll, 3)
        self.retype_button = QPushButton("再练本句")
        self.retype_button.hide()
        self.retype_button.clicked.connect(self._repeat_paragraph)
        source_heading.addWidget(self.retype_button)
        source_layout.addLayout(source_heading)
        self.typing_box = QWidget()
        typing = QVBoxLayout(self.typing_box)
        typing.setContentsMargins(0, 0, 0, 0)
        source_layout.addWidget(self.typing_box, 1)
        self.visual_prompt_panel = QFrame(); self.visual_prompt_panel.setObjectName("CourseVisualPrompt")
        self.visual_prompt_panel.setStyleSheet("#CourseVisualPrompt { background: white; border: 1px solid #dde8e2; border-radius: 10px; }")
        visual_layout = QVBoxLayout(self.visual_prompt_panel); visual_layout.setContentsMargins(16, 12, 16, 12); visual_layout.setSpacing(8)
        self.visual_prompt_instruction = QLabel(""); self.visual_prompt_instruction.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.visual_prompt_instruction.setStyleSheet("color: #173323; font-weight: 600;")
        self.visual_prompt_image = QLabel(""); self.visual_prompt_image.setAlignment(Qt.AlignmentFlag.AlignCenter); self.visual_prompt_image.setMinimumHeight(110)
        visual_layout.addWidget(self.visual_prompt_instruction); visual_layout.addWidget(self.visual_prompt_image)
        self.visual_prompt_panel.hide(); typing.addWidget(self.visual_prompt_panel)
        self.text_browser = FocusTextBrowser(); self.text_browser.setObjectName("PracticeSource"); self.text_browser.setReadOnly(True)
        self.text_browser.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth); self.text_browser.document().defaultTextOption().setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.text_browser.clicked.connect(lambda: QTimer.singleShot(0, self._restore_focus)); typing.addWidget(self.text_browser, stretch=1)
        self.text_browser.word_selected.connect(self.word_collection_requested.emit)
        source_layout.addWidget(self._build_translation_panel(), 1)
        self.translate_article_button = QPushButton("翻译整篇文章")
        self.translate_article_button.setProperty("variant", "ghost")
        self.translate_article_button.clicked.connect(self.translate_article_requested.emit)
        source_heading.insertWidget(2, self.translate_article_button)
        input_card = QFrame(); input_card.setObjectName("PracticeInputCard"); input_card.setMinimumHeight(154)
        input_layout = QVBoxLayout(input_card); input_layout.setContentsMargins(16, 8, 16, 10); input_layout.setSpacing(5)
        heading = QHBoxLayout(); title = QLabel("我的输入"); title.setProperty("role", "section-title"); self.input_feedback = QLabel("等待输入"); self.input_feedback.setProperty("role", "muted")
        title.setFont(smooth_font(title.font()))
        heading.addWidget(title); heading.addStretch(1); heading.addWidget(self.input_feedback); input_layout.addLayout(heading)
        self.input_edit = PracticeInputEdit(); self.input_edit.key_received.connect(self._handle_key); self.input_edit.clicked.connect(lambda: QTimer.singleShot(0, self._restore_focus)); input_layout.addWidget(self.input_edit, stretch=1)
        self.next_button = QPushButton("下一句（Enter）")
        self.next_button.setProperty("variant", "primary")
        self.next_button.clicked.connect(self._next_sentence)
        self.next_button.hide()
        heading.addWidget(self.next_button)
        vertical = QSplitter(Qt.Orientation.Vertical); vertical.setChildrenCollapsible(False); vertical.addWidget(source); vertical.addWidget(input_card); vertical.setStretchFactor(0, 3); vertical.setStretchFactor(1, 2); vertical.setSizes([490, 210])
        self.source_card = source
        self.input_card = input_card
        self.practice_panel = panel
        self.vertical = vertical
        self.listen_scroll = QScrollArea()
        self.listen_scroll.setFrameShape(QFrame.NoFrame)
        self.listen_scroll.setWidgetResizable(True)
        self.listen_scroll.setMinimumHeight(138)
        self.listen_scroll.setStyleSheet("QScrollArea { background:transparent; border:none; }")
        self.listening = ListeningPanel()
        self.writing.stop_audio.connect(self.listening.stop)
        self.listening.speed_selected.connect(self._select_speed)
        self.listening.mode_requested.connect(self._listen)
        self.listening.return_focus.connect(self._listen_focus)
        self.listening.recording_changed.connect(self._listen_shortcuts)
        self.listening.advance.connect(self._listen_next)
        self.listening.practice_again.connect(self._listen_again)
        self.listening.position = self._dictation_position
        self.listen_scroll.setWidget(self.listening)
        self.listening.feedback.result_ready.connect(self._reveal_score, Qt.QueuedConnection)
        self.listen_scroll.hide()
        layout.addWidget(self.listen_scroll, 3)
        layout.addWidget(vertical, 2)
        return panel

    def _build_translation_panel(self) -> QWidget:
        self.translation_scroll = QScrollArea()
        self.translation_scroll.setFrameShape(QFrame.NoFrame)
        self.translation_scroll.setWidgetResizable(True)
        self.translation_scroll.setFocusPolicy(Qt.NoFocus)
        self.translation_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("SentenceReviewSurface")
        body.setFont(smooth_font(body.font()))
        content = QVBoxLayout(body)
        content.setContentsMargins(2, 0, 8, 6)
        content.setSpacing(11)
        self.translation_scroll.setWidget(body)
        self.translation_scroll.hide()
        self.review = WordReview()
        self.review.collect.connect(self.word_collection_requested)
        content.addWidget(self.review)
        self.translation_source = QLabel("", self)
        self.translation_source.setObjectName("SentenceTranslationSource")
        self.translation_source.hide()
        self.translation_body = QFrame()
        self.translation_body.setObjectName("SentenceTranslationBody")
        row = QHBoxLayout(self.translation_body)
        row.setContentsMargins(8, 7, 10, 7)
        row.setSpacing(11)
        accent = QFrame()
        accent.setObjectName("TranslationAccent")
        accent.setFixedWidth(4)
        row.addWidget(accent)
        self.translation_status = QLabel("完成当前句后显示翻译")
        self.translation_status.setObjectName("SentenceTranslationStatus")
        row.addWidget(self.translation_status)
        self.translation_text = QLabel("翻译尚未显示")
        self.translation_text.setObjectName("SentenceTranslationText")
        self.translation_text.setFont(smooth_font(self.translation_text.font()))
        self.translation_text.setTextFormat(Qt.PlainText)
        self.translation_text.setWordWrap(True)
        self.translation_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.translation_text, 1)
        self.copy_button = QPushButton("复制中文")
        self.copy_button.setIcon(QIcon(str(resource_root() / "icons" / "review-copy.svg")))
        self.copy_button.setProperty("variant", "ghost")
        self.copy_button.setFocusPolicy(Qt.NoFocus)
        self.copy_button.clicked.connect(self._copy_translation)
        row.addWidget(self.copy_button)
        self.translation_stack = QVBoxLayout()
        self.translation_stack.addWidget(self.translation_body)
        content.addLayout(self.translation_stack)

        self.explanation_card = QFrame()
        self.explanation_card.setObjectName("SentenceExplanation")
        box = QVBoxLayout(self.explanation_card)
        box.setContentsMargins(15, 7, 12, 10)
        box.setSpacing(5)
        header = QHBoxLayout()
        header.addWidget(ReviewIcon("chat"))
        title = QLabel("本句讲解")
        title.setFont(smooth_font(title.font()))
        title.setProperty("role", "section-title")
        header.addWidget(title)
        header.addStretch()
        self.auto_explain = ExplainSwitch()
        self.auto_explain.clicked.connect(self._auto_explain_changed)
        header.addWidget(self.auto_explain)
        header.addSpacing(14)
        self.note_button = QPushButton("这句怎么讲  F2")
        self.note_button.setProperty("variant", "ghost")
        self.note_button.setCheckable(True)
        self.note_button.setFocusPolicy(Qt.NoFocus)
        self.note_button.setToolTip("仅发送当前英文句给所选服务，已有讲解直接从本机读取")
        self.note_button.clicked.connect(self._toggle_note)
        self.note_button.hide()
        header.addWidget(self.note_button)
        box.addLayout(header)
        self.note_text = ExplanationText()
        self.note_text.hide()
        box.addWidget(self.note_text)
        self.whole_translation = QPushButton("展开整段译文")
        self.whole_translation.setCheckable(True)
        self.whole_translation.setFocusPolicy(Qt.NoFocus)
        self.whole_translation.toggled.connect(self.translation_body.setVisible)
        self.whole_translation.toggled.connect(lambda on: self.whole_translation.setText("收起整段译文" if on else "展开整段译文"))
        self.whole_translation.hide()
        self.again = QPushButton("再练一遍")
        self.again.hide()
        self.again.clicked.connect(self._repeat_paragraph)
        actions = QHBoxLayout()
        self.retry_button = QPushButton("重新生成 AI 翻译")
        self.retry_button.clicked.connect(lambda: self._request_translation(True))
        self.edit_button = QPushButton("编辑翻译")
        self.edit_button.clicked.connect(lambda: self.edit_translation_requested.emit(self.current_sentence))
        for btn in (self.whole_translation, self.again):
            actions.addWidget(btn)
        actions.addStretch()
        for btn in (self.retry_button, self.edit_button):
            btn.setProperty("variant", "ghost")
            actions.addWidget(btn)
        self.translation_stack.addLayout(actions)
        self.translation_stack.addWidget(self.explanation_card)
        self.expression_title = QLabel("重点表达")
        self.expression_title.setObjectName("SentenceExpressionsTitle")
        content.addWidget(self.expression_title)
        self.expressions_label = QLabel()
        self.expressions_label.setObjectName("SentenceExpressionsText")
        self.expressions_label.setWordWrap(True)
        self.expressions_label.setTextFormat(Qt.PlainText)
        self.expressions_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        content.addWidget(self.expressions_label)
        self.notes = NotePanel()
        self.notes.hints_changed.connect(self._refresh_hints)
        content.addWidget(self.notes)
        content.addStretch()
        return self.translation_scroll

    @property
    def current_sentence(self) -> ArticleSentence | None:
        return self.learning.current_sentence if self.learning else None

    def start_practice(self, material: PracticeMaterial, sentences: list[ArticleSentence], settings: AppSettings) -> None:
        self._course_mode = False
        self.notes.begin()
        self.review_indices = set()
        self._course_translations = ()
        self._course_core_words = ()
        self._course_core_patterns = ()
        self._course_visual_prompts = ()
        self.translate_article_button.setVisible(True)
        self.speech_controls.show()
        self.text_browser.set_word_collection_enabled(True)
        self._start_session(material, sentences, settings)

    def start_course_practice(
        self,
        material: PracticeMaterial,
        sentences: list[ArticleSentence],
        translations: tuple[str, ...],
        core_words: tuple[tuple[str, ...], ...],
        core_patterns: tuple[tuple[str, ...], ...],
        visual_prompts: tuple[CourseVisualPrompt | None, ...],
        settings: AppSettings,
        review_indices=(),
        source_keys=(),
        source_numbers=None,
    ) -> None:
        self.notes.begin(source_keys, source_numbers)
        try:
            self.auto_explain.setChecked(bool(self.notes.store and self.notes.store.option("auto_explain")))
        except sqlite3.Error:
            self.auto_explain.setChecked(False)
        self.review_indices = set(review_indices)
        self._course_mode = True
        self._course_translations = translations
        self._course_core_words = core_words
        self._course_core_patterns = core_patterns
        self._course_visual_prompts = visual_prompts
        self.translate_article_button.setVisible(False)
        self.text_browser.set_word_collection_enabled(True)
        self.speech_controls.show()
        self._start_session(material, sentences, settings)

    def _start_session(self, material: PracticeMaterial, sentences: list[ArticleSentence], settings: AppSettings) -> None:
        if self.writing.active:
            self._leave_writing()
        self.writing.reset()
        self._typing_home = None
        self._extra_typing.clear()
        self.resume_typing.hide()
        if self.listening.mode:
            self._leave_listening()
        self._live_stats = settings.show_live_stats
        self._font_size = max(18, min(26, settings.font_size + 4))
        self._lesson_theme(settings.theme)
        self.draft_button.setVisible(self._course_mode)
        self.notebook.setVisible(not self._course_mode)
        self.back_button.setText("‹  课程目录" if self._course_mode else "返回")
        self.layout().insertWidget(1 if self._course_mode else 3, self.main_splitter, 1)
        self.material = material; self.sentences = sentences; self._emitted_attempts = 0; self._prepared_sentence_index = -1; self._auto_read_sentence_index = -1
        leading_whitespace = len(material.section_text) - len(material.section_text.lstrip())
        self._section_start_offset = sentences[0].start_offset - leading_whitespace
        absolute = self._section_start_offset + material.resume_character_index
        sentence_index = len(sentences) - 1; local_position = len(sentences[-1].text)
        for index, sentence in enumerate(sentences):
            if absolute < sentence.start_offset:
                sentence_index = index; local_position = 0; break
            if sentence.start_offset <= absolute < sentence.end_offset:
                sentence_index = index; local_position = max(0, min(absolute - sentence.start_offset, len(sentence.text))); break
        self._first_pass = None
        self._lookup_active = False
        self.learning = SentenceLearningSession(sentences, case_sensitive=settings.case_sensitive, idle_pause_seconds=settings.idle_pause_seconds, start_sentence_index=sentence_index, start_character_index=local_position)
        self.session = TypingSession(material.section_text, case_sensitive=settings.case_sensitive, start_position=material.resume_character_index)
        self._displayed_state = None
        self.stats_frame.setVisible(settings.show_live_stats)
        self.title_label.setText(material.article_title)
        self.title_label.setToolTip(material.article_title)
        self._show_translation = settings.show_translation_after_sentence
        self.note_model = settings.route("lesson")[1]
        self._auto_translate = settings.translation_auto_on_demand
        self._expressions = ()
        self.speech_controls.set_speed(self.preferred_speed or settings.tts_speed)
        self._font_size = max(18, min(26, settings.font_size + 4))
        self._apply_font()
        self._show_sentence()
        if self.isVisible():
            self._timer.start()
        QTimer.singleShot(0, self._restore_focus)

    def _handle_key(self, event: QKeyEvent) -> None:
        if not self.learning or not self.session or self.writing.active: return
        if self.listening.mode == "speak" or self.listening.extra_dictation:
            return
        if event.key() == Qt.Key.Key_Escape: self._toggle_pause(); return
        if self.learning.state == SentenceLearningState.LEARNING_PAUSED:
            self._set_input_active(False)
            if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
                self._repeat_current_sentence()
                return
            if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter} and not event.isAutoRepeat(): self._next_sentence()
            return
        if event.matches(QKeySequence.StandardKey.Paste): return
        if event.key() == Qt.Key.Key_Backspace:
            if self.learning.handle_backspace() and self.session.handle_backspace(): self.input_feedback.setText("已回退一格"); self.learning_activity.emit("typing_activity")
            self._refresh(); return
        if event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier): return
        character = self._event_text(event)
        if not character: return
        result = self.learning.handle_character(character)
        if result is None: return
        self._prepare_current_sentence_content()
        self.session.handle_character(character)
        if (
            self.learning.state == SentenceLearningState.LEARNING_PAUSED
            and self.learning.current_index == len(self.sentences) - 1
        ):
            self.session.skip_whitespace_to(len(self.session.content))
        self.learning_activity.emit("typing_activity")
        self.input_feedback.setText("输入正确" if result else "输入错误，已继续前进")
        self._emit_new_attempts(); self._refresh()
        if self.learning.state == SentenceLearningState.LEARNING_PAUSED:
            self.learning_activity.emit("sentence_completed")
            if self.listening.mode:
                self._leave_listening()
            if self._course_mode:
                self._show_course_translation()
            elif self._show_translation and self._auto_translate:
                self._request_translation(False)
            else:
                if self._show_translation:
                    self.translation_status.setText("按需翻译")
                    self.translation_text.setText("已完成本句")
                    self.expressions_label.setText("点击「翻译本句」查看译文和重点表达。")
                    self.retry_button.setText("翻译本句")
                    self.retry_button.show()
                self.next_button.setVisible(True)
            self._completed_review(self._expressions)
            if self._can_auto_explain() and self.auto_explain.isChecked():
                self.note_button.click()
            self._auto_read_completed_sentence()

    def _event_text(self, event: QKeyEvent) -> str:
        if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter}: return "\n"
        if event.key() == Qt.Key.Key_Tab: return "\t"
        text = event.text(); return text if len(text) == 1 and text.isprintable() else ""

    def _sync_timing_state(self) -> None:
        if not self.learning or self.learning.state == self._displayed_state:
            return
        state = self.learning.state
        self._displayed_state = state
        hint = self._STATE_HINTS.get(state, "")
        if state == SentenceLearningState.TYPING:
            hint += input_clock_hint(self.learning.idle_pause_seconds)
        if state == SentenceLearningState.LEARNING_PAUSED and self.learning.current_index in self.review_indices:
            hint = "有效计时已暂停。按 Space 重听整段，按 Enter 继续。"
        self.state_label.setText(hint)
        self.pause_button.setText("继续" if state == SentenceLearningState.MANUAL_PAUSED else "暂停")
        self._set_input_active(state in {
            SentenceLearningState.WAITING_FIRST_INPUT,
            SentenceLearningState.TYPING,
            SentenceLearningState.IDLE_PAUSED,
        })

    def _toggle_pause(self) -> None:
        if not self.learning: return
        if self.writing.active:
            self.writing.pause()
            self.pause_button.setText("继续" if self.writing.paused else "暂停")
            self.modes.setEnabled(not self.writing.paused)
            return
        if self.listening.mode:
            self._leave_listening()
        self.learning.toggle_manual_pause(wait_for_input=True)
        self._update_stats()
        if self.learning.state == SentenceLearningState.MANUAL_PAUSED:
            self.learning_paused.emit()
        elif self.learning.state == SentenceLearningState.LEARNING_PAUSED:
            self.input_edit.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self._restore_focus()

    def _listen_only(self):
        return self.writing.active or self.listening.mode == "speak" or self.listening.extra_dictation

    def _reveal_score(self):
        feedback = self.listening.feedback
        if feedback.card.isVisible() and not self.listening.recording:
            # A short viewport may not fit the full feedback. Keep the score in view.
            target = feedback if feedback.height() <= self.listen_scroll.viewport().height() else feedback.score
            self.listen_scroll.ensureWidgetVisible(target, 0, 8)

    def _dictation_position(self):
        if self.listening.extra_dictation:
            return len(self.listening.extra_input.text())
        return self.learning.current_session.position

    def _listen_focus(self):
        if self._lookup_active or self.notebook.editor.hasFocus():
            return
        if self.writing.active:
            self.writing.focus_answer()
        elif self.listening.mode == "speak":
            self.listening.setFocus(Qt.OtherFocusReason)
        elif self.listening.extra_dictation:
            self.listening.extra_input.setFocus(Qt.OtherFocusReason)
        else:
            self.input_edit.setFocus(Qt.OtherFocusReason)
            self._restore_focus()

    def _toggle_draft(self):
        if self.notebook.isHidden():
            self._suspend_input()
            self.listening.cancel_record()
            self.notebook.show()
            self.main_splitter.setSizes([820, 420])
            self.notebook.editor.setFocus()
        else:
            self.notebook.hide()
            self._listen_focus()

    def _writing_position(self, index, total):
        indices = self.writing.indices
        self.steps.show_step(indices.index(index), len(indices))
        self.sentence_label.setText(f"第 {indices.index(index)+1} / {len(indices)} 句")
        self.write_scroll.verticalScrollBar().setValue(0)

    def _writing_shortcuts(self, comparing):
        self.shortcuts.setText("空格   听原句　　　 F2   讲解　　　 Tab   草稿本" if comparing
                               else "Esc   暂停　　　 Ctrl + D   查词　　　 Tab   草稿本")

    def _enter_writing(self, *, direct=False):
        if self.writing.active or not self.learning or self.listening.recording:
            return
        index = self.listening.index if self.listening.mode else self.learning.current_index
        if self.learning.state in (SentenceLearningState.MANUAL_PAUSED, SentenceLearningState.COMPLETED):
            (self.listen_button if self.listening.mode else self.return_typing).setChecked(True)
            return
        self._leave_listening()
        self.resume_typing.hide()
        self._suspend_input()
        self.learning_paused.emit()
        self.write_button.setChecked(True)
        self.vertical.hide()
        self.stats_frame.hide()
        self.progress_label.hide()
        self.state_label.hide()
        self.shortcuts.show()
        self.writing.layout().insertWidget(0, self.modebar)
        self.modebar.show()
        self.write_scroll.show()
        self.writing.begin(self, index)
        if not direct and self.writing.index == index and not self.writing.comparing:
            self.writing.assistance("switch")

    def _leave_writing(self):
        panel = self.writing
        panel.remember()
        self.listening.stop()
        panel.active = False
        panel.paused = False
        self.modes.setEnabled(True)
        self.pause_button.setText("暂停")
        self.return_typing.setChecked(True)
        self.practice_panel.layout().insertWidget(0, self.modebar)
        self.modebar.show()
        self.write_scroll.hide()
        panel.tools.hide()
        self.shortcuts.hide()
        self.vertical.show()
        self.stats_frame.setVisible(self._live_stats)
        self.progress_label.show()
        self.state_label.show()
        index = self.learning.current_index
        self.sentence_label.setText(f"第 {index+1} / {len(self.sentences)} 句")
        self.steps.show_step(index, len(self.sentences))

    def _to_typing(self):
        if self.writing.active:
            index = self.writing.index
            self._leave_writing()
            if index >= 0 and index != self.learning.current_index:
                self._switch_course_typing(index)
        self._leave_listening()
        self.resume_typing.setVisible(self.extra_typing)
        self._listen_focus()

    @property
    def extra_typing(self):
        return self._typing_home is not None

    def _restore_course_typing(self):
        if self._typing_home:
            self._switch_course_typing(self._typing_home[0].current_index)
            self._listen_focus()

    def _switch_course_typing(self, index):
        # Practise the selected sentence without skipping a partially typed
        # course item or recording a full lesson for an out-of-order drill.
        self._suspend_input()
        snapshot = (self.learning, self.session, self._first_pass,
                    self._auto_read_sentence_index, self._prepared_sentence_index)
        if self._typing_home is None:
            self._typing_home = snapshot
        else:
            self._extra_typing[self.learning.current_index] = snapshot
        if index == self._typing_home[0].current_index:
            saved, self._typing_home = self._typing_home, None
        else:
            saved = self._extra_typing.pop(index, None)
        if saved:
            (self.learning, self.session, self._first_pass, self._auto_read_sentence_index,
             self._prepared_sentence_index) = saved
        else:
            self.learning = SentenceLearningSession(
                self.sentences, case_sensitive=self.learning.case_sensitive,
                idle_pause_seconds=self.learning.idle_pause_seconds, start_sentence_index=index)
            self.session = TypingSession(self.material.section_text, case_sensitive=self.learning.case_sensitive,
                                         start_position=self.current_sentence.start_offset - self._section_start_offset)
            self._first_pass = None
            self._auto_read_sentence_index = self._prepared_sentence_index = -1
        self._displayed_state = None
        self._show_sentence()
        if self.learning.state == SentenceLearningState.LEARNING_PAUSED:
            self._show_course_translation()
            self._completed_review()

    def _listen(self, mode, index=None):
        if not self.learning or not self._course_mode:
            return
        if self.learning.state == SentenceLearningState.MANUAL_PAUSED:
            self.return_typing.setChecked(True)
            self.state_label.setText("当前已暂停，按 Esc 继续后可进入听说练习。")
            return
        if self.learning.state == SentenceLearningState.COMPLETED:
            return
        panel = self.listening
        current = self.learning.current_index
        if self.writing.active:
            index = self.writing.index if self.writing.index >= 0 else current
            self._leave_writing()
        if index is None:
            index = panel.index if panel.mode else current
        if index in self.review_indices or panel.recording:
            return
        if panel.mode == mode and panel.index == index:
            return
        self._suspend_input()
        self.learning_paused.emit()
        if not panel.mode:
            self._draft_before_listening = not self.notebook.isHidden()
            self.notebook.hide()
        if panel.index != index:
            key = self.notes.source_keys[index] if index < len(self.notes.source_keys) else ""
            chinese = self._course_translations[index] if index < len(self._course_translations) else ""
            words = self._course_core_words[index] if index < len(self._course_core_words) else ()
            panel.open_sentence(index, key, self.sentences[index].normalized_text, chinese,
                                words, self.speech_controls.speed)
        else:
            panel.stop()
            panel.message()
        panel.extra_dictation = mode == "dictate" and (
            current != index or self.learning.state == SentenceLearningState.LEARNING_PAUSED)
        panel.show_mode(mode)
        self.resume_typing.hide()
        self.source_card.hide()
        self.vertical.setVisible(not self._listen_only())
        self.listen_scroll.show()
        self.listen_scroll.verticalScrollBar().setValue(0)
        self.listen_button.setChecked(True)
        self.progress_label.hide()
        self.sentence_label.setText(f"第 {index + 1} / {len(self.sentences)} 句")
        self.steps.show_step(index, len(self.sentences))
        self.stats_frame.setVisible(self._live_stats and not self._listen_only())
        self.state_label.setVisible(not self._listen_only())
        self.shortcuts.show()
        self._listen_shortcuts(False)
        self._listen_focus()

    def _listen_shortcuts(self, recording):
        self.write_button.setEnabled(not recording and bool(self.notes.source_keys and self.writing.context))
        if recording:
            self.shortcuts.setText("空格   停止并保存　　　 Esc   取消录音")
            return
        self.shortcuts.setText("空格   对比播放　　　 R   录音　　　 Enter   下一句"
                               if self.listening.mode == "speak" else "Ctrl + R   重听　　　 Tab   草稿本")
        if self.listening.index != self.learning.current_index:
            self.shortcuts.setText(self.shortcuts.text() + f"　　　 跟打保留在第 {self.learning.current_index + 1} 句")

    def _leave_listening(self):
        if not self.listening.mode:
            return
        self.listening.leave()
        self.resume_typing.setVisible(self.extra_typing)
        self.listen_scroll.hide()
        self.return_typing.setChecked(True)
        self.shortcuts.hide()
        self.vertical.show()
        self.source_card.show()
        self.stats_frame.setVisible(self._live_stats)
        self.state_label.show()
        self.progress_label.show()
        self.sentence_label.setText(f"第 {self.learning.current_index + 1} / {len(self.sentences)} 句")
        self.steps.show_step(self.learning.current_index, len(self.sentences))
        self.notebook.setVisible(self._draft_before_listening)
        self._listen_focus()

    def _listen_again(self):
        panel = self.listening
        if panel.index != self.learning.current_index:
            self._listen("dictate")
            panel.extra_input.clear()
            return
        self._leave_listening()
        if self.learning.state == SentenceLearningState.LEARNING_PAUSED:
            self._repeat_paragraph()

    def _listen_next(self):
        # Only the typing engine can complete an item. Previewing later recordings
        # is independent of the saved course cursor and never invents a keystroke.
        index = self.listening.index
        if index == self.learning.current_index and self.learning.state == SentenceLearningState.LEARNING_PAUSED:
            self._leave_listening()
            self._next_sentence()
            if self.learning.state == SentenceLearningState.WAITING_FIRST_INPUT:
                self._listen("speak")
        elif index + 1 < len(self.sentences) and index + 1 not in self.review_indices:
            self._listen("speak", index + 1)
        else:
            self._leave_listening()
            self.input_feedback.setText("跟读结束，继续原来的跟打")

    def _listen_key(self, watched, event):
        if self._lookup_active:
            return False
        key = event.key()
        panel = self.listening
        if key in (Qt.Key_Tab, Qt.Key_Backtab) and event.modifiers() in (Qt.NoModifier, Qt.ShiftModifier):
            if event.isAutoRepeat():
                return True
            if watched is self.notebook.editor:
                self.notebook.hide()
                self._listen_focus()
            else:
                self.listening.cancel_record()
                if self.notebook.isHidden():
                    self._toggle_draft()
                else:
                    self.notebook.editor.setFocus()
            return True
        if not panel.mode or watched is self.notebook.editor:
            return False
        if panel.mode == "dictate" and key == Qt.Key_R and event.modifiers() == Qt.ControlModifier:
            if not event.isAutoRepeat():
                panel.play("standard")
            return True
        if event.modifiers() != Qt.NoModifier:
            return False
        if key == Qt.Key_Escape:
            if not event.isAutoRepeat():
                if panel.recording:
                    panel.cancel_record()
                else:
                    self._leave_listening()
            return True
        if panel.mode != "speak":
            return False
        if key not in (Qt.Key_Space, Qt.Key_R, Qt.Key_Enter, Qt.Key_Return):
            return False
        if not event.isAutoRepeat():
            if key == Qt.Key_R or (key == Qt.Key_Space and panel.recording):
                panel.toggle_record()
            elif key == Qt.Key_Space:
                panel.play_comparison()
            elif not panel.recording:
                self._listen_next()
        return True

    def _repeat_paragraph(self):
        if not self.learning or self.learning.state != SentenceLearningState.LEARNING_PAUSED:
            return
        if not self._first_pass:
            self._first_pass = (self.learning, self.session)
        self.learning = SentenceLearningSession(
            self.sentences, case_sensitive=self.learning.case_sensitive,
            idle_pause_seconds=self.learning.idle_pause_seconds,
            start_sentence_index=self.learning.current_index,
        )
        self.session = TypingSession(self.material.section_text, case_sensitive=self.learning.case_sensitive,
                                     start_position=self.current_sentence.start_offset - self._section_start_offset)
        self._auto_read_sentence_index = -1
        self._show_sentence()
        self.input_edit.setFocus()
        self._restore_focus()

    def _next_sentence(self) -> None:
        if not self.learning or self.learning.state != SentenceLearningState.LEARNING_PAUSED: return
        if self.extra_typing:
            self._restore_course_typing()
            return
        if self._first_pass:
            self.learning, self.session = self._first_pass
            self._first_pass = None
        self.learning_activity.emit("next_item")
        if self.learning.next_sentence():
            self.input_edit.setFocus()
            self._show_sentence()
            self._restore_focus()
        else:
            self._timer.stop()
            self._sync_timing_state()
            self.session_completed.emit(self.current_snapshot())

    def _refresh_hints(self):
        if self.notes.current and self.review.source == self.current_sentence.text:
            options = dict(self.review.options, expressions=self.notes.current.hints)
            self.review.display(self.review.source, self.review.database, **options)

    def _show_sentence(self) -> None:
        if self.listening.mode:
            self._leave_listening()
        self.modebar.setVisible(self._course_mode and self.learning.current_index not in self.review_indices)
        self.write_button.setEnabled(bool(self.notes.source_keys and self.writing.context))
        self.return_typing.setChecked(True)
        self.resume_typing.setVisible(self.extra_typing)
        if self.extra_typing:
            self.resume_typing.setText(f"回到跟打进度 · 第 {self._typing_home[0].current_index + 1} 句")
        self.retype_button.hide()
        self.steps.show_step(self.learning.current_index, len(self.sentences) if self._course_mode else 0)
        self._compact_typing(self._course_mode and self.learning.current_index not in self.review_indices
                             and self._current_visual_prompt() is None)
        self.review.gloss_status.clear()
        self.notes.clear()
        sentence = self.current_sentence
        if not sentence or not self.learning: return
        self.translation_scroll.hide()
        self.typing_box.show()
        self.whole_translation.setChecked(False)
        self.whole_translation.hide()
        self.again.hide()
        self.translation_body.show()
        self.translation_status.setVisible(not self._course_mode)
        self.explanation_card.hide()
        self.next_button.setText("下一句（Enter）")
        if self.extra_typing:
            self.next_button.setText("回到跟打进度（Enter）")
        self.note_button.hide()
        self.note_button.setChecked(False)
        self.note_button.setText("展开  F2  ∨" if self._course_mode else "这句怎么讲  F2")
        self.note_text.clear()
        self.note_text.hide()
        self.translation_scroll.verticalScrollBar().setValue(0)
        if self.session:
            local_start = sentence.start_offset - self._section_start_offset
            self.session.skip_whitespace_to(local_start)
        self._expressions = ()
        self.input_feedback.setText("等待输入")
        self.sentence_label.setText(f"第 {self.learning.current_index + 1} / {len(self.sentences)} 句")
        prompt = self._current_visual_prompt()
        self._set_visual_prompt(prompt)
        self.translation_source.setText(
            "" if prompt is not None and prompt.hide_answer else sentence.normalized_text
        ); self.translation_status.setText("完成当前句后显示课程译文" if self._course_mode else "完成当前句后显示翻译")
        self.translation_text.setText("翻译尚未显示"); self.expressions_label.setText("暂无"); self._set_translation_actions(False); self._refresh()
        self.speech_sentence_changed.emit(sentence.normalized_text)

    def _completed_review(self, expressions=()) -> None:
        self._compact_typing(False)
        index = self.learning.current_index
        paragraph = index in self.review_indices
        self.retype_button.setVisible(self._course_mode and not paragraph)
        self.typing_box.hide()
        self.translation_scroll.show()
        self.source_title.setText("整段回顾" if paragraph else "当前句原文")
        self.whole_translation.setVisible(paragraph)
        self.again.setVisible(paragraph)
        self.translation_body.setVisible(self.whole_translation.isChecked() if paragraph else self._course_mode or self._show_translation)
        show_note = not paragraph and (self._course_mode or self._show_translation)
        self.explanation_card.setVisible(show_note)
        self._space_translation()
        self.auto_explain.setVisible(self._can_auto_explain())
        self.note_button.setVisible(show_note)
        if paragraph:
            self.next_button.setText("继续（Enter）")
            self.copy_button.hide()
        show_expressions = not paragraph and self.expressions_label.text() not in ("", "暂无", "暂无重点表达")
        self.expression_title.setVisible(show_expressions and self.translation_status.text() != "按需翻译")
        self.expressions_label.setVisible(show_expressions)
        core = self._course_core_words[index] if index < len(self._course_core_words) else ()
        store = self.notebook.store
        topic = self.notebook.topic
        translation = ""
        if self._course_mode or self.translation_status.text() in ("已缓存", "人工修改", "AI 翻译"):
            translation = self.translation_text.text()
        if paragraph:
            self.notes.show_summary(topic)
        elif self.notes.store and topic and (self._course_mode or self._show_translation):
            patterns = self._course_core_patterns[index] if index < len(self._course_core_patterns) else ()
            expressions = self.notes.sentence(topic, index, self.current_sentence, translation,
                                              core, patterns, expressions)
            if self._course_mode:
                self.expression_title.hide()
                self.expressions_label.hide()
        self.review.display(self.current_sentence.text, store.db if store else None, paragraph=paragraph,
                            core=core, expressions=expressions, translation=translation,
                            book=topic.book if topic else "", size=self._font_size,
                            source_key=self.notes.source_keys[index] if index < len(self.notes.source_keys) else "")
        self.translation_scroll.verticalScrollBar().setValue(0)

    def _space_translation(self) -> None:
        # Keep normal control spacing on paragraph reviews and article toolbars.
        separate = self._course_mode and not self.explanation_card.isHidden()
        self.translation_stack.setSpacing(self.translation_text.fontMetrics().lineSpacing() if separate else -1)

    def _can_auto_explain(self) -> bool:
        if not self._course_mode or not self.learning:
            return False
        index = self.learning.current_index
        return (index not in self.review_indices and index < len(self.notes.source_keys)
                and bool(self.notes.source_keys[index]))

    def _auto_explain_changed(self, enabled: bool) -> None:
        try:
            if self.notes.store:
                self.notes.store.set_option("auto_explain", enabled)
        except sqlite3.Error:
            self.notes.status("自动讲解设置未能保存，本次练习仍然生效。")
        if enabled and self._can_auto_explain() and not self.note_button.isChecked():
            self.note_button.click()

    def _toggle_note(self, checked: bool) -> None:
        if not self.learning or self.learning.state != SentenceLearningState.LEARNING_PAUSED:
            self.note_button.setChecked(not checked)
            return
        self.note_button.setText("收起  F2  ∧" if checked else "展开  F2  ∨")
        self.note_text.setVisible(checked)
        self.translation_scroll.verticalScrollBar().setValue(0)
        if checked:
            self.note_requested.emit(self.current_sentence, self.note_model)

    def show_note(self, text: str, *, retry: bool = False) -> None:
        self.note_text.setText(text)
        if retry:
            self.note_button.setChecked(False)
            self.note_button.setText("重试讲解  F2")

    def _request_translation(self, retry: bool) -> None:
        if self._course_mode:
            self._show_course_translation()
            return
        if self.current_sentence:
            self.retry_button.hide()
            self.expressions_label.hide()
            self.expression_title.hide()
            self.translation_status.setText("正在翻译……"); self.translation_text.setText("请稍候，您也可以按 Enter 继续下一句。")
            self.next_button.setVisible(True)
            self.translation_requested.emit(self.current_sentence, retry)

    def show_translation(self, translation: SentenceTranslation, *, cached: bool = False) -> None:
        label = "人工修改" if translation.is_user_edited else ("已缓存" if cached else "AI 翻译")
        self.translation_status.setText(label); self.translation_text.setText(translation.chinese_translation or "暂无翻译")
        self.expressions_label.setText("\n".join(f"• {item.get('expression', '')}：{item.get('meaning', '')}" for item in translation.key_expressions) or "暂无")
        self.learning_activity.emit("meaning_revealed")
        self._set_translation_actions(True)
        self._expressions = translation.key_expressions
        if not self.translation_scroll.isHidden():
            self._completed_review(self._expressions)

    def show_translation_failed(self, message: str) -> None:
        self.translation_status.setText("翻译失败"); self.translation_text.setText(message)
        self.retry_button.setText("重试翻译"); self._set_translation_actions(True)

    def _set_translation_actions(self, visible: bool) -> None:
        if self._course_mode:
            self.retry_button.setVisible(False)
            self.edit_button.setVisible(False)
            self.copy_button.setVisible(visible)
            self.next_button.setVisible(bool(self.learning and self.learning.state == SentenceLearningState.LEARNING_PAUSED))
            return
        if visible and self.translation_status.text() != "翻译失败":
            self.retry_button.setText("重新生成 AI 翻译")
        self.retry_button.setVisible(visible); self.edit_button.setVisible(visible); self.copy_button.setVisible(visible)
        self.next_button.setVisible(bool(self.learning and self.learning.state == SentenceLearningState.LEARNING_PAUSED))

    def _show_course_translation(self) -> None:
        if not self.learning:
            return
        index = self.learning.current_index
        translation = self._course_translations[index] if index < len(self._course_translations) else ""
        self.translation_status.setText("课程译文")
        self.translation_text.setText(translation or "本句暂无中文译文。")
        if self.current_sentence:
            self.translation_source.setText(self.current_sentence.normalized_text)
        words = self._course_core_words[index] if index < len(self._course_core_words) else ()
        patterns = self._course_core_patterns[index] if index < len(self._course_core_patterns) else ()
        expressions = [f"• 句型：{pattern}" for pattern in patterns]
        if words:
            expressions.append(f"• 核心词：{' · '.join(words)}")
        self.expressions_label.setText("\n".join(expressions) or "暂无重点表达")
        self.learning_activity.emit("meaning_revealed")
        self._set_translation_actions(True)

    def _copy_translation(self) -> None:
        QApplication.clipboard().setText(self.translation_text.text())

    def _select_speed(self, speed: float) -> None:
        self.preferred_speed = speed
        self.speech_controls.set_speed(speed)
        self.speed_selected.emit(speed)
        if not self.listening.mode:
            self._request_speech(speed)

    def _request_speech(self, speed: float) -> None:
        self._suspend_input()
        if self.current_sentence:
            self.learning_activity.emit("audio_started")
            self.speech_requested.emit(
                self.current_sentence.normalized_text,
                speed,
                self.speech_controls,
            )
        QTimer.singleShot(0, self._restore_focus)

    def _prepare_current_sentence_content(self) -> None:
        if not self.learning:
            return
        sentence_index = self.learning.current_index
        if sentence_index == self._prepared_sentence_index or not self.current_sentence:
            return
        self._prepared_sentence_index = sentence_index
        self.content_preparation_requested.emit(
            self.current_sentence,
            self.speech_controls.speed,
        )

    def _repeat_current_sentence(self) -> None:
        if not self.learning or self.learning.state != SentenceLearningState.LEARNING_PAUSED:
            return
        self._request_speech(self.speech_controls.speed)

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        if event.type() == QEvent.KeyPress and self._course_mode and self.learning:
            if self._listen_key(watched, event):
                return True
        if watched is self.notebook.editor or watched is self.listening.extra_input:
            return False
        if self.writing.active and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Escape and not self._lookup_active:
                if not event.isAutoRepeat():
                    self._toggle_pause()
                return True
            return not self._lookup_active and self.writing.handle_key(event)
        if event.type() == QEvent.Type.FontChange and watched is self.translation_text:
            self._space_translation()
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_F2 and self.note_button.isVisible():
            if not event.isAutoRepeat() and not self._lookup_active and not event.modifiers():
                self.note_button.click()
            return True
        if event.type() == QEvent.Type.MouseButtonPress and watched in (
            self.translation_body, self.translation_text, self.translation_source,
            self.expressions_label, self.text_browser.viewport(),
        ):
            self._suspend_input()
        if event.type() == QEvent.Type.KeyPress and watched in (
            self.text_browser, self.translation_text, self.expressions_label,
        ):
            # Keep selection and copy shortcuts on the reading widget until the next edit.
            shortcuts = (
                Qt.KeyboardModifier.ControlModifier
                | Qt.KeyboardModifier.AltModifier
                | Qt.KeyboardModifier.MetaModifier
            )
            if self._lookup_active or event.modifiers() & shortcuts:
                return super().eventFilter(watched, event)
            if event.key() in {Qt.Key.Key_Backspace, Qt.Key.Key_Return, Qt.Key.Key_Enter} or (
                len(event.text()) == 1 and event.text().isprintable()
            ):
                self._restore_focus()
                self._handle_key(event)
                return True
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            if not event.isAutoRepeat():
                self._toggle_pause()
            return True
        should_repeat = (
            event.type() == QEvent.Type.KeyPress
            and not self.listening.mode
            and event.key() == Qt.Key.Key_Space
            and not event.isAutoRepeat()
            and bool(self.learning)
            and self.learning.state == SentenceLearningState.LEARNING_PAUSED
        )
        if should_repeat:
            self._repeat_current_sentence()
            return True
        return super().eventFilter(watched, event)

    def _auto_read_completed_sentence(self) -> None:
        if not self.learning:
            return
        sentence_index = self.learning.current_index
        if sentence_index == self._auto_read_sentence_index:
            return
        self._auto_read_sentence_index = sentence_index
        self._request_speech(self.speech_controls.speed)

    def _emit_new_attempts(self) -> None:
        if not self.learning or self._first_pass or self.extra_typing: return
        while self._emitted_attempts < len(self.learning.attempts):
            self.attempt_completed.emit(self.learning.attempts[self._emitted_attempts]); self._emitted_attempts += 1

    def _refresh(self) -> None:
        if not self.learning or not self.session: return
        current = self.learning.current_session; sentence = self.learning.current_sentence
        self.progress_label.setText(f"进度 {self.session.position} / {len(self.session.content)}")
        prompt = self._current_visual_prompt()
        answer_visible = not (
            prompt is not None and prompt.hide_answer and not current.is_complete
        )
        if prompt is None:
            source_title = "当前句原文"
        elif not answer_visible:
            source_title = "识别图片"
        elif prompt.prompt_type == "illustrated_word":
            source_title = "品牌名与介绍"
        else:
            source_title = "当前答案"
        self.source_title.setText("整段跟打" if self.learning.current_index in self.review_indices else source_title)
        self.text_browser.setVisible(answer_visible)
        self.text_browser.setPlainText(sentence.text)
        if answer_visible:
            self.translation_source.setText(sentence.normalized_text)
        self._render_source(current); self._render_input(current); self._update_stats()

    def _current_visual_prompt(self) -> CourseVisualPrompt | None:
        if not self._course_mode or not self.learning:
            return None
        index = self.learning.current_index
        if index >= len(self._course_visual_prompts):
            return None
        return self._course_visual_prompts[index]

    def _set_visual_prompt(self, prompt: CourseVisualPrompt | None) -> None:
        if prompt is None:
            self.visual_prompt_panel.hide()
            self.visual_prompt_image.clear()
            self.visual_prompt_image.setText("")
            return
        self.visual_prompt_panel.show()
        self.visual_prompt_instruction.setText(prompt.instruction_zh)
        self.visual_prompt_image.setAccessibleDescription(prompt.alt_text)
        renderer = QSvgRenderer(str(prompt.resolved_asset_path))
        if not renderer.isValid():
            self.visual_prompt_image.setPixmap(QPixmap())
            self.visual_prompt_image.setText("车标素材暂时无法显示")
            return
        canvas = QPixmap(420, 190)
        canvas.fill(Qt.GlobalColor.white)
        view_box = renderer.viewBoxF()
        available_width = 360.0
        available_height = 140.0
        scale = min(
            available_width / max(view_box.width(), 1.0),
            available_height / max(view_box.height(), 1.0),
        )
        width = view_box.width() * scale
        height = view_box.height() * scale
        target = QRectF((420.0 - width) / 2.0, (190.0 - height) / 2.0, width, height)
        painter = QPainter(canvas)
        renderer.render(painter, target)
        painter.end()
        self.visual_prompt_image.setText("")
        self.visual_prompt_image.setPixmap(canvas.scaledToHeight(112, Qt.SmoothTransformation))

    def _render_source(self, current: TypingSession) -> None:
        dark = self.palette().window().color().lightness() < 128
        selections=[]
        if current.position: selections.append(self._selection(0,current.position,QColor("#93deb7" if dark else "#136637")))
        for typed in current.typed_characters:
            if not typed.is_correct: selections.append(self._selection(typed.position,typed.position+1,QColor("#fecaca" if dark else "#b42318"),QColor("#4a2528" if dark else "#fee4e2"),True))
        if not current.is_complete: selections.append(self._selection(current.position,current.position+1,self.palette().text().color(),QColor("#174a35" if dark else "#dff6e9"),False))
        self.text_browser.setExtraSelections(selections); cursor=self.text_browser.textCursor(); cursor.setPosition(min(current.position,len(current.content))); self.text_browser.setTextCursor(cursor); self.text_browser.ensureCursorVisible()

    def _render_input(self, current: TypingSession) -> None:
        dark=self.palette().window().color().lightness()<128; doc=self.input_edit.document(); doc.clear(); cursor=QTextCursor(doc)
        if current.start_position:
            fmt=QTextCharFormat(); fmt.setForeground(QColor("#99ac9c" if dark else "#496555")); cursor.insertText(current.content[:current.start_position],fmt)
        for typed in current.typed_characters:
            fmt=QTextCharFormat(); fmt.setForeground(QColor("#d9f3e4" if dark else "#18392a") if typed.is_correct else QColor("#fecaca" if dark else "#b42318"))
            if not typed.is_correct: fmt.setBackground(QColor("#4a2528" if dark else "#fee4e2")); fmt.setFontUnderline(True)
            cursor.insertText(typed.actual_char,fmt)
        cursor.movePosition(QTextCursor.MoveOperation.End); self.input_edit.setTextCursor(cursor); self.input_edit.ensureCursorVisible()

    def _selection(self,start,end,foreground,background=None,underline=False):
        selection=QTextEdit.ExtraSelection(); cursor=QTextCursor(self.text_browser.document()); cursor.setPosition(start); cursor.setPosition(end,QTextCursor.MoveMode.KeepAnchor); selection.cursor=cursor
        fmt=QTextCharFormat(); fmt.setForeground(foreground); fmt.setFontUnderline(underline)
        if background: fmt.setBackground(background)
        selection.format=fmt; return selection

    def _update_stats(self) -> None:
        if not self.learning or not self.session: return
        snap = self.current_snapshot()
        self._sync_timing_state()
        self.wpm_value.setText(f"{snap.wpm:.1f}")
        self.cpm_value.setText(f"{snap.cpm:.1f}")
        self.accuracy_value.setText(f"{snap.accuracy:.1f}%")
        self.errors_value.setText(str(snap.error_keystrokes))
        self.active_value.setText(f"{snap.elapsed_active_seconds:.1f} 秒")

    def current_snapshot(self) -> SessionSnapshot:
        assert self.session is not None and self.learning is not None
        timing = self.learning.timing_snapshot()
        snap = self.session.snapshot()
        self.session.timing_breakdown = {
            "total_elapsed_seconds": timing.total_elapsed_seconds,
            "learning_seconds": timing.learning_seconds,
            "idle_seconds": timing.idle_seconds,
            "manual_paused_seconds": timing.manual_paused_seconds,
        }
        return replace(
            snap,
            elapsed_active_seconds=timing.active_seconds,
            paused_seconds=timing.learning_seconds + timing.idle_seconds + timing.manual_paused_seconds,
            wpm=calculate_wpm(snap.correct_characters, timing.active_seconds),
            cpm=calculate_cpm(snap.correct_characters, timing.active_seconds),
        )

    def _stat(self,row,title):
        box=QHBoxLayout(); label=QLabel(title); label.setProperty("role","metric-title"); value=QLabel("-"); value.setStyleSheet("font-size:21px; font-weight:600;"); box.addWidget(label); box.addWidget(value); row.addLayout(box); return value

    def apply_settings(self, settings: AppSettings):
        self._live_stats = settings.show_live_stats
        self.stats_frame.setVisible(settings.show_live_stats and not self._listen_only())
        self._font_size = max(18, min(26, settings.font_size + 4))
        self._lesson_theme(settings.theme)
        self._show_translation = settings.show_translation_after_sentence
        self.note_model = settings.route("lesson")[1]
        self._auto_translate = settings.translation_auto_on_demand
        self.refresh_colors()

    def refresh_colors(self):
        if self.learning and self.session:
            self._apply_font()
            self._render_source(self.learning.current_session)
            self._render_input(self.learning.current_session)

    def _lesson_theme(self, theme):
        from english_typing_trainer.ui.theme import resolve_theme
        self.listening.theme(theme)
        self.writing.theme(theme, self._font_size + 12)
        dark = resolve_theme(theme) == "dark"
        bg, ink, mint, accent, line = (("#193229","#d1ebe2","#22563e","#aff1bf","#365844") if dark
                                      else ("#ffffff","#243e37","#d9f8e2","#0c7033","#c5e5d2"))
        self.modebar.setStyleSheet(f"""
            QWidget#pills {{border:1px solid {line};border-radius:22px;background:{bg};}}
            QPushButton#plain {{color:{ink};font-size:17px;background:transparent;
                                 border:0;padding:7px 14px;min-height:28px;border-radius:20px;}}
            QPushButton#plain:checked, QPushButton#plain:hover {{color:{accent};background:{mint};font-weight:600;}}
        """)
        self.write_scroll.viewport().setStyleSheet("background:transparent")
        self.speech_controls.speed_buttons.theme(theme)
        self.setObjectName("LessonPage")
        self.setAttribute(Qt.WA_StyledBackground, True)
        bg = "#12241e" if resolve_theme(theme) == "dark" else "#eaf9f3"
        self.setStyleSheet(f"QWidget#LessonPage, QWidget#LessonPanel, QSplitter#LessonSplit "
                           f"{{ background:{bg}; }}" if self._course_mode else "")
        self.main_splitter.setObjectName("LessonSplit")
        self.practice_panel.setObjectName("LessonPanel")
        self.listen_scroll.viewport().setStyleSheet("background:transparent")

    def _compact_typing(self, compact):
        self._compact = compact
        self.source_card.setMaximumHeight(215 if compact else 16777215)
        self.input_card.setMaximumHeight(166 if compact else 16777215)
        self.vertical.setMaximumHeight(390 if compact else 16777215)
        self._apply_font()

    def _apply_font(self) -> None:
        for editor in (self.text_browser, self.input_edit):
            font = editor.font()
            large = getattr(self, "_compact", False)
            font.setPixelSize(self._font_size + (10 if large else 0))
            font.setWeight(QFont.Weight.DemiBold if large else QFont.Weight.Normal)
            editor.setFont(smooth_font(font))
            editor.document().setDefaultFont(font)

    def resizeEvent(self,event) -> None:
        super().resizeEvent(event); self.main_splitter.setOrientation(Qt.Orientation.Vertical if self.width()<1100 else Qt.Orientation.Horizontal)

    def _suspend_input(self) -> None:
        if self.learning:
            self.learning.suspend_input()
            self._sync_timing_state()

    def begin_lookup(self) -> None:
        if self._lookup_active:
            return
        if self.listening.mode:
            self.listening.interrupt()
        self._lookup_in_notebook = self.notebook.editor.hasFocus()
        self._lookup_active = True
        self._suspend_input()
        self.learning_paused.emit()

    def end_lookup(self) -> None:
        if not self._lookup_active:
            return
        self._lookup_active = False
        if self.isVisible() and self.learning and self.learning.state != SentenceLearningState.COMPLETED:
            # Esc and Enter still belong to the editor while paused or reading.
            if getattr(self, "_lookup_in_notebook", False):
                self.notebook.editor.setFocus()
                return
            if self.listening.mode or self.writing.active:
                self._listen_focus()
                return
            self.input_edit.setFocus(Qt.FocusReason.OtherFocusReason)
            self._restore_focus()

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Hide:
            if self.listening.mode:
                self.listening.interrupt()
            elif self.writing.active:
                self.listening.stop()
            self._timer.stop()
            self._suspend_input()
        elif event.type() == QEvent.Type.Show and self.learning and self.learning.state != SentenceLearningState.COMPLETED:
            self._timer.start()
        elif event.type() == QEvent.Type.WindowDeactivate and self.isVisible() and self.learning and not self._lookup_active:
            if self.listening.mode:
                self.listening.interrupt()
                self._suspend_input()
                self.learning_paused.emit()
                return super().event(event)
            state = self.learning.state
            if state in {SentenceLearningState.TYPING, SentenceLearningState.IDLE_PAUSED}:
                self.learning.focus_lost()
                self._update_stats()
            if state != SentenceLearningState.MANUAL_PAUSED:
                self.learning_paused.emit()
        return super().event(event)

    def _restore_focus(self) -> None:
        if self._listen_only():
            self._listen_focus()
            return
        if self.notebook.editor.hasFocus() or self._lookup_active or not self.learning or self.learning.state in {SentenceLearningState.LEARNING_PAUSED, SentenceLearningState.MANUAL_PAUSED, SentenceLearningState.COMPLETED}:
            self._set_input_active(False); return
        self._set_input_active(True); self.input_edit.setFocus(Qt.FocusReason.OtherFocusReason); cursor=self.input_edit.textCursor(); cursor.movePosition(QTextCursor.MoveOperation.End); self.input_edit.setTextCursor(cursor); self.input_edit.ensureCursorVisible()

    def _set_input_active(self, active: bool) -> None:
        self.input_edit.setCursorWidth(2 if active else 0)
