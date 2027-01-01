from __future__ import annotations

from collections import Counter, deque
from datetime import datetime
from dataclasses import replace
from pathlib import Path
import logging
import re
import sqlite3

from PySide6.QtCore import QPoint, QRect, QEvent, QSignalBlocker, QSize, Qt, QTimer, QUrl, QThreadPool
from PySide6.QtGui import QAction, QCloseEvent, QDesktopServices, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QProgressDialog,
    QMenu,
    QMessageBox,
    QPushButton,
    QDialog,
    QStackedWidget,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from english_typing_trainer.application.context import AppContext
from english_typing_trainer import __version__
from english_typing_trainer.branding import APP_NAME, APP_TAGLINE
from english_typing_trainer.models.article import Article
from english_typing_trainer.models.practice import PracticeMaterial
from english_typing_trainer.models.sentence import ArticleSentence
from english_typing_trainer.services.credential_store import mask_api_key, mask_secret, credential_storage_label
from english_typing_trainer.database.sentence_repositories import SentenceAttemptRepository
from english_typing_trainer.services.ai_services import probe_openai, speech_provider, speech_request, text_provider
from english_typing_trainer.services.translation_provider import DeepSeekTranslationProvider, TranslationProviderError
from english_typing_trainer.services.audio_playback import AudioPlaybackService
from english_typing_trainer.services.practice_feedback import mistaken_sentences, record_result
from english_typing_trainer.services.tts_provider import MiniMaxTTSProvider, TTSProviderError
from english_typing_trainer.ui.history_page import HistoryPage
from english_typing_trainer.ui.practice_view import PracticeView
from english_typing_trainer.ui.result_dialog import ResultDialog
from english_typing_trainer.ui.segmented_control import SegmentedControl
from english_typing_trainer.ui.session_detail_dialog import SessionDetailDialog
from english_typing_trainer.ui.sentence_practice_view import SentencePracticeView
from english_typing_trainer.ui.sentence_notes import SentenceNotes
from english_typing_trainer.services.study_notebook import Topic
from english_typing_trainer.ui.translation_tasks import TranslationWorker
from english_typing_trainer.ui.tts_tasks import TTSWorker
from english_typing_trainer.ui.settings_page import SettingsDialog, SettingsPage
from english_typing_trainer.ui.settings_pause import SettingsPause
from english_typing_trainer.ui.special_practice_page import SpecialPracticePage
from english_typing_trainer.ui.statistics_page import StatisticsPage
from english_typing_trainer.ui.study_overview import StudyOverview
from english_typing_trainer.ui.theme import apply_theme, resource_root
from english_typing_trainer.ui.vocabulary_page import VocabularyPage
from english_typing_trainer.services.word_books import WordBooks
from english_typing_trainer.services.lexicon import lemma
from english_typing_trainer.services.context_gloss import clean_meaning, word_pattern
from english_typing_trainer.ui.word_learning_page import WordLearningPage
from english_typing_trainer.ui.fsrs_review_page import FsrsReviewPage
from english_typing_trainer.services.daily_study import BookScope, DailyStudy
from english_typing_trainer.services.adaptive_review import AdaptiveReview
from english_typing_trainer.ui.course_page import CoursePage
from english_typing_trainer.ui.home_page import HomePage
from english_typing_trainer.ui.navigation_icons import navigation_icon
from english_typing_trainer.services.home_learning import HomeLearningService, LearningTarget
from english_typing_trainer.ui.learning_content_page import LearningContentPage
from english_typing_trainer.ui.vocabulary_tasks import VocabularyTask
from english_typing_trainer.services.dictionary_provider import FreeDictionaryProvider
from english_typing_trainer.services.word_explanation_provider import DeepSeekWordExplanationProvider
from english_typing_trainer.models.vocabulary import VocabularyAttempt
from english_typing_trainer.models.learning_content import (
    CourseCapabilityItem,
    LearningContentRef,
)
from english_typing_trainer.services.course_learning import CourseLearningSession
from english_typing_trainer.services.sentence_learning import SentenceLearningState
from english_typing_trainer.services.sentence_segmentation import SentenceSegmentationService
from english_typing_trainer.services.article_proofreading import (
    ArticleProofreadingError,
    DeepSeekArticleProofreadingProvider,
)
from english_typing_trainer.ui.article_proofreading_dialog import ArticleProofreadingDialog
from english_typing_trainer.ui.article_proofreading_tasks import ArticleProofreadingWorker
from english_typing_trainer.ui.vocabulary_quick_access import VocabularyQuickAccess
from english_typing_trainer.ui.today_learning_time import TodayLearningTimeBar
from english_typing_trainer.ui.chinese_article_dialog import ChineseArticleDialog
from english_typing_trainer.services.text_importer import read_text_file
from english_typing_trainer.ui.reading_page import ReadingPage
from english_typing_trainer.ui.reading_controller import ReadingController
from english_typing_trainer.ui.reading_import_dialog import ReadingImportDialog
from english_typing_trainer.typing_engine.language import count_cjk_characters, is_chinese_typing_text


class SidebarButton(QPushButton):
    def initStyleOption(self, option):
        super().initStyleOption(option)
        # Keep a consistent icon gutter without changing the accessible name.
        option.text = "  " + option.text


class MainWindow(QMainWindow):
    PAGE_HOME = 0
    PAGE_COURSES = 1
    PAGE_LEARNING_CONTENT = 2
    PAGE_SPECIAL_PRACTICE = 3
    PAGE_STATISTICS = 4
    PAGE_SETTINGS = -1  # Sidebar action only, not a stack index.
    PAGE_VOCABULARY = 5
    PAGE_PERFORMANCE = 6
    PAGE_HISTORY = 7

    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self.context = context
        self.settings = self.context.settings_service.get_settings()
        self.daily_study = DailyStudy(self.context.fsrs_review_service)
        self._review_scope_key = "all"
        self._review_day = None
        self.articles: list[Article] = []
        self.current_material: PracticeMaterial | None = None
        self.current_course_session: CourseLearningSession | None = None
        self.current_course_capability_item: CourseCapabilityItem | None = None
        self.current_course_return: tuple[str, str] | None = None
        self._retry_source: PracticeMaterial | None = None
        self.current_practice_saved = True
        self._lookup_view = None
        self._lookup_session = None
        self.preview_special_material: PracticeMaterial | None = None
        self._logger = logging.getLogger(__name__)

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(resource_root() / "icons" / "shiju.svg")))
        self.setMinimumSize(1280, 720)
        self.resize(1500, 1000)

        self.practice_view = PracticeView()
        self.practice_view.session_completed.connect(self._handle_session_completed)
        self.practice_view.back_requested.connect(self._leave_practice_view)
        self.practice_view.speech_requested.connect(self._request_speech)
        self.practice_view.speech_sentence_changed.connect(self._speech_sentence_changed)
        self.practice_view.word_collection_requested.connect(self._collect_selected_word)
        self.practice_view.learning_activity.connect(self._track_learning_activity)
        self.practice_view.learning_paused.connect(self._pause_learning)
        self.sentence_practice_view = SentencePracticeView()
        for view in (self.practice_view, self.sentence_practice_view):
            view.notebook.repository = self.context.course_repository
        self.sentence_practice_view.review.pronounce.connect(self._pronounce_word)
        self.sentence_practice_view.review.gloss_requested.connect(self._request_inline_gloss)
        self.sentence_practice_view.session_completed.connect(self._handle_session_completed)
        self.sentence_practice_view.back_requested.connect(self._leave_practice_view)
        self.sentence_practice_view.attempt_completed.connect(self._save_sentence_attempt)
        self.sentence_practice_view.translation_requested.connect(self._request_sentence_translation)
        self.sentence_practice_view.edit_translation_requested.connect(self._edit_sentence_translation)
        self.sentence_practice_view.translate_article_requested.connect(self._translate_current_article)
        self.sentence_practice_view.speech_requested.connect(self._request_speech)
        self.sentence_practice_view.speed_selected.connect(self._sentence_speed_selected)
        self.sentence_practice_view.speech_sentence_changed.connect(self._speech_sentence_changed)
        self.sentence_practice_view.content_preparation_requested.connect(
            self._prepare_sentence_content
        )
        self.sentence_practice_view.word_collection_requested.connect(self._collect_selected_word)
        self.sentence_practice_view.learning_activity.connect(self._track_learning_activity)
        self.sentence_practice_view.learning_paused.connect(self._pause_learning)
        self._sentence_attempts = SentenceAttemptRepository(self.context.database.connect)
        self._sentence_attempt_ids: list[int] = []
        self._thread_pool = QThreadPool(self)
        self._thread_pool.setMaxThreadCount(3)
        self.sentence_practice_view.notes.bind(self.context, self._thread_pool)
        self.sentence_notes = SentenceNotes(self.sentence_practice_view, self.context, self._thread_pool)
        self._translation_workers: set[TranslationWorker] = set()
        self._bulk_running = False
        self._bulk_worker: TranslationWorker | None = None
        self._proofreading_workers: set[ArticleProofreadingWorker] = set()
        self._proofreading_article_ids: set[int] = set()
        self._proofreading_missing_key_notified = False
        self._tts_workers: set[TTSWorker] = set()
        self._active_tts_worker: TTSWorker | None = None
        self._active_speech_control = None
        self._active_speech_text = ""
        self._active_speech_ref: LearningContentRef | None = None
        self._active_course_activity_ref: LearningContentRef | None = None
        self.audio_playback = AudioPlaybackService(self)
        self.audio_playback.state_changed.connect(self._speech_playback_state_changed)
        self.audio_playback.playback_failed.connect(self._speech_playback_failed)
        panel = self.sentence_practice_view.listening
        panel.bind(self.context, self.audio_playback)
        panel.request_audio.connect(self._listening_reference)
        panel.stop_audio.connect(self._stop_listening_audio)
        panel.play_recording.connect(self._play_local_take)
        panel.source.lookup_requested.connect(self._lookup_browser)
        writing = self.sentence_practice_view.writing
        writing.context = self.context
        writing.favorites = panel.favorites
        writing.request_audio.connect(self._writing_audio)
        writing.collect.connect(self._writing_collect)
        writing.assess.connect(self.sentence_notes.assess_writing)

        self._settings_pause: SettingsPause | None = None
        self._settings_tasks = {}
        self._preview_audio = None
        self.settings_page = SettingsPage(str(self.context.paths.data_dir.resolve()))
        self.settings_page.save_button.clicked.connect(self._save_settings)
        self.settings_page.open_data_dir_button.clicked.connect(self._open_data_dir)
        self.settings_page.backup_database_button.clicked.connect(self._backup_database)
        self.settings_page.restore_database_button.clicked.connect(self._restore_database)
        self.settings_page.export_diagnostics_button.clicked.connect(self._export_diagnostics)
        self.settings_page.about_button.clicked.connect(self._show_about)
        self.settings_page.save_api_key_button.clicked.connect(self._save_api_key)
        self.settings_page.save_openai_key_button.clicked.connect(self._save_openai_key)
        self.settings_page.delete_openai_key_button.clicked.connect(
            lambda: self._confirm_delete_key("OpenAI", lambda: self._save_openai_key(delete=True)))
        self.settings_page.test_openai_button.clicked.connect(self._test_openai)
        self.settings_page.delete_api_key_button.clicked.connect(lambda: self._confirm_delete_key("DeepSeek", self._delete_api_key))
        self.settings_page.test_api_button.clicked.connect(self._test_api_connection)
        self.settings_page.save_tts_key_button.clicked.connect(self._save_tts_key)
        self.settings_page.delete_tts_key_button.clicked.connect(lambda: self._confirm_delete_key("MiniMax", self._delete_tts_key))
        self.settings_page.test_tts_button.clicked.connect(self._test_tts_connection)
        self.settings_page.preview_voice_button.clicked.connect(self._preview_voice)
        self.settings_page.clear_tts_cache_button.clicked.connect(self._clear_tts_cache)
        self.history_page = HistoryPage()
        self.history_page.view_detail_requested.connect(self._show_session_detail)
        self.history_page.delete_session_requested.connect(self._delete_session)
        self.statistics_page = StatisticsPage()
        self.study_overview = StudyOverview()
        self.study_overview.range_changed.connect(self._refresh_study_overview)
        self.study_overview.details_requested.connect(lambda: self._switch_page(self.PAGE_PERFORMANCE))
        self.course_page = CoursePage(
            self.context.course_repository,
            self.context.course_progress_service,
        )
        self.course_page.lesson_start_requested.connect(self._start_course_lesson)
        self.course_page.paragraph_requested.connect(self._start_course_paragraph)
        self.course_page.capability_requested.connect(self._start_course_capability)
        self.special_practice_page = SpecialPracticePage()
        self.special_practice_page.generate_requested.connect(self._generate_special_preview)
        self.special_practice_page.start_preview_requested.connect(self._start_preview_special_practice)
        self.special_practice_page.start_saved_requested.connect(self._start_saved_special_practice)
        self.special_practice_page.refresh_requested.connect(self._refresh_special_practice_page)
        self.special_practice_page.start_today_review_requested.connect(self._start_fsrs_review)
        self.special_practice_page.collection_requested.connect(self._review_section)
        self.vocabulary_page = VocabularyPage(database=self.context.database)
        self.vocabulary_page.extra_review.clicked.connect(self._start_extra_review)
        self.vocabulary_page.generate_words.clicked.connect(self.special_practice_page.generate_words)
        self.vocabulary_page.sources.visit.connect(self._visit_word_source)
        self.vocabulary_page.undo_bar.requested.connect(self._undo_mastery)
        self._undo_states = []
        self._undo_sense = None
        self.vocabulary_page.sense_panel.changed.connect(self._set_sense_mastery)
        self.vocabulary_page.sentence_practice_requested.connect(self._start_saved_special_practice)
        self.vocabulary_page.refresh_requested.connect(self._refresh_vocabulary_page)
        self.vocabulary_page.add_requested.connect(self._add_vocabulary_word)
        self.vocabulary_page.refresh_gloss_requested.connect(self._refresh_book_gloss)
        self.vocabulary_page.save_requested.connect(self._save_vocabulary_item)
        self.vocabulary_page.archive_requested.connect(self._set_vocabulary_archived)
        self.vocabulary_page.mastery_requested.connect(self._set_vocabulary_mastery)
        self.vocabulary_page.mastery_many_requested.connect(self._set_vocabulary_mastery_many)
        self.vocabulary_page.review_requested.connect(self._open_word_learning)
        self.vocabulary_page.open_learning_requested.connect(self._open_word_learning)
        self.vocabulary_page.play_requested.connect(self._play_vocabulary_word)
        self.vocabulary_page.delete_requested.connect(self._delete_vocabulary_entry)
        self.vocabulary_page.delete_many_requested.connect(self._delete_vocabulary_entries)
        self.vocabulary_page.row_learning_requested.connect(self._start_vocabulary_row)
        self.vocabulary_page.scope_changed.connect(lambda _scope:self._refresh_vocabulary_page())
        self.vocabulary_page.today_review_requested.connect(self._start_book_review)
        self.vocabulary_page.review_scope.currentIndexChanged.connect(self._refresh_review_banner)
        self.current_vocabulary_article_id = None
        self.word_learning_page = WordLearningPage()
        self.word_learning_page.mastery_requested.connect(self._set_vocabulary_mastery)
        self.word_learning_page.back_requested.connect(self._leave_word_learning)
        self.word_learning_page.attempt_completed.connect(self._record_vocabulary_attempt)
        self.word_learning_page.play_word_requested.connect(self._play_word_from_learning)
        self.word_learning_page.play_sentence_requested.connect(
            lambda text: self._request_speech(
                text, self.settings.tts_speed, self.practice_view.speech_controls
            ) if text else None
        )
        self.word_learning_page.current_entry_changed.connect(self._ensure_current_word_enrichment)
        self.word_learning_page.context_changed.connect(self._ensure_current_context_enrichment)
        self.word_learning_page.context_changed.connect(self._show_drill_mastery)
        self.word_learning_page.retry_enrichment_requested.connect(self._retry_current_word_enrichment)
        self.word_learning_page.learning_activity.connect(self._track_learning_activity)
        self.fsrs_review_page = FsrsReviewPage()
        self.fsrs_review_page.back_requested.connect(self._finish_review)
        self.fsrs_review_page.section_requested.connect(self._review_section)
        self.fsrs_review_page.scope_requested.connect(self._start_fsrs_review)
        self.fsrs_review_page.play_requested.connect(self._play_review_word)
        self.fsrs_review_page.missing_gloss.connect(self._request_review_gloss)
        self._review_gloss_tasks = {}
        self.fsrs_review_page.review_finished.connect(self._pause_learning)
        self.fsrs_review_page.rated.connect(self._review_updated)
        self.fsrs_review_page.reload_requested.connect(lambda: self._start_fsrs_review(self._review_scope_key))
        self.fsrs_review_page.stop_requested.connect(self._stop_review_audio)
        self.fsrs_review_page.defer_requested.connect(self._defer_fsrs_card)
        self.fsrs_review_page.learning_activity.connect(self._track_fsrs_learning_activity)
        self._vocabulary_workers: set[VocabularyTask] = set()
        self._pending_saved_words: dict[str, int] = {}
        self._enrichment_loading: set[tuple[int,str]] = set()
        self._enrichment_errors: dict[tuple[int,str],str] = {}

        self._build_ui()
        shelf = self.learning_content_page.shelf
        for excerpt in (shelf.before, shelf.current, shelf.after):
            excerpt.picked.connect(self._lookup_excerpt)
        self.sentence_practice_view.review.lookup_requested.connect(self._lookup_review_word)
        for browser in (self.reading_page.source_text, self.practice_view.text_browser,
                        self.sentence_practice_view.text_browser):
            browser.lookup_requested.connect(self._lookup_browser)
        self.settings_dialog = SettingsDialog(self.settings_page, self)
        self.settings_dialog.finished.connect(self._settings_closed)
        self.settings_shortcut = QShortcut(QKeySequence("Ctrl+,"), self)
        self.settings_shortcut.setAutoRepeat(False)
        self.settings_shortcut.activated.connect(self._show_settings)
        QApplication.styleHints().colorSchemeChanged.connect(self._system_theme_changed)
        self.stack.currentChanged.connect(self._learning_page_changed)
        self._learning_timer = QTimer(self)
        self._learning_timer.setInterval(1000)
        self._learning_timer.timeout.connect(self._tick_learning_time)
        self._learning_timer.start()
        self._apply_settings()
        self._reload_articles()
        self._refresh_history()
        self._refresh_statistics()
        self._refresh_vocabulary_page()

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("RootShell")
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(218)
        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(12, 18, 12, 18)
        sidebar_layout.setSpacing(10)

        app_title = QLabel(APP_NAME)
        app_title.setProperty("role", "app-title")
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        brand_icon = QLabel()
        brand_icon.setFixedSize(36, 36)
        brand_icon.setPixmap(self.windowIcon().pixmap(36, 36))
        brand_row.addWidget(brand_icon)
        brand_row.addWidget(app_title, stretch=1)
        app_subtitle = QLabel(APP_TAGLINE)
        app_subtitle.setProperty("role", "subtitle")
        sidebar_layout.addLayout(brand_row)
        sidebar_layout.addWidget(app_subtitle)
        sidebar_layout.addSpacing(8)

        self.stack = QStackedWidget()
        self.home_page = HomePage()
        self.home_page.resume_requested.connect(self._resume_target)
        self.home_page.article_library_requested.connect(lambda: self._show_library("typing"))
        self.home_page.chinese_typing_requested.connect(self._show_chinese_typing)
        self.home_page.reading_requested.connect(self._show_reading)
        self.home_page.courses_requested.connect(self._show_courses)
        self.home_page.special_practice_requested.connect(self._show_special_practice)
        self.home_page.vocabulary_requested.connect(lambda: self._review_section("words"))
        self.home_page.fsrs_review_requested.connect(self._start_fsrs_review)
        self.home_page.statistics_requested.connect(self._show_statistics)
        self.daily_learning_card = self.home_page.daily_learning_card
        self.library_page = self._build_library_page()
        self.reading_page = ReadingPage()
        self.reading_controller = ReadingController(
            self.context, self.reading_page, self._thread_pool, lambda: self.settings, self
        )
        self.home_learning = HomeLearningService(self.context, self.reading_controller.service)
        self.reading_page.library_requested.connect(self._return_to_articles)
        self.reading_page.speech_requested.connect(self._request_speech)
        self.reading_page.sentence_requested.connect(lambda: self._speech_sentence_changed(""))
        self.reading_page.word_collection_requested.connect(self._collect_reading_word)
        self.reading_page.typing_requested.connect(self._start_reading_typing)
        self.reading_page.learning_activity.connect(self._track_learning_activity)
        self.reading_controller.network_waiting.connect(self._reading_network_wait)
        self.reading_controller.cache_updated.connect(self._reading_cache_updated)
        page = self.learning_content_page = LearningContentPage(
            self.context, self.reading_controller.service, self.reading_page, self.library_page,
            self.practice_mode_control,
        )
        self.article_list = page.catalog.rows
        self.search_input = page.catalog.search
        self.empty_state = page.catalog.empty
        self._preview_id = None
        page.content_stack.currentChanged.connect(lambda _: self._sync_navigation())
        page.shelf.selected.connect(self._select_article)
        for view in (page.catalog, page.shelf):
            view.launch.connect(self._launch_article)
            view.add.connect(self._add_article)
            view.manage.connect(self._article_menu)
        for page in (
            self.home_page, self.course_page, self.learning_content_page,
            self.special_practice_page, self.study_overview,
            self.vocabulary_page, self.statistics_page, self.history_page,
        ):
            self.stack.addWidget(page)
        self.stack.addWidget(self.practice_view)
        self.stack.addWidget(self.sentence_practice_view)
        self.stack.addWidget(self.word_learning_page)
        self.stack.addWidget(self.fsrs_review_page)

        self.nav_buttons: dict[int, QPushButton] = {}
        nav_specs = [
            (self.PAGE_HOME, "首页", "home"),
            (self.PAGE_COURSES, "系统课程", "course"),
            (self.PAGE_LEARNING_CONTENT, "自主学习", "book"),
            (self.PAGE_SPECIAL_PRACTICE, "复习中心", "review"),
            (self.PAGE_STATISTICS, "学习统计", "stats"),
            (self.PAGE_SETTINGS, "设置", "settings"),
        ]
        for index, text, icon_type in nav_specs:
            button = SidebarButton(text)
            button.setIcon(QIcon(str(resource_root() / "icons" / f"nav-{icon_type}.svg")))
            button.setIconSize(QSize(28, 28))
            button.setCursor(Qt.PointingHandCursor)
            button.setProperty("nav", "true")
            if index == self.PAGE_SETTINGS:
                sidebar_layout.addStretch(1)
                button.setFocusPolicy(Qt.NoFocus)
                button.setToolTip("设置 (Ctrl+,)")
                button.clicked.connect(self._show_settings)
            elif index == self.PAGE_LEARNING_CONTENT:
                button.clicked.connect(lambda: self._show_library())
            else:
                button.clicked.connect(lambda checked=False, idx=index: self._switch_page(idx))
            sidebar_layout.addWidget(button)
            self.nav_buttons[index] = button

        version_label = QLabel(f"版本 {__version__}")
        version_label.setProperty("role", "subtitle")
        sidebar_layout.addWidget(version_label)

        content = QFrame()
        content.setObjectName("ContentArea")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        self.today_learning_time_bar = TodayLearningTimeBar()
        self.page_title = QLabel()
        self.page_title.setStyleSheet("font-size:26px;font-weight:700;")
        self.page_back = QPushButton()
        self.page_back.setProperty("variant", "ghost")
        self.page_back.clicked.connect(self._back_to_parent)
        self.history_link = QPushButton(navigation_icon("history"), "练习记录  ›")
        self.history_link.setProperty("variant", "home-outline")
        self.history_link.clicked.connect(self._show_history)
        bar = self.today_learning_time_bar.layout()
        bar.insertWidget(0, self.page_back)
        bar.insertWidget(1, self.page_title)
        bar.insertWidget(2, self.history_link)
        self.dictionary_mode_button = QPushButton(navigation_icon("words"), "随手词典")
        self.dictionary_mode_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.dictionary_shortcut = QShortcut(QKeySequence("Ctrl+D"), self)
        self.dictionary_shortcut.setAutoRepeat(False)
        self.dictionary_shortcut.activated.connect(self._open_dictionary_card)
        self.dictionary_mode_button.setToolTip("打开随手词典 (Ctrl+D)")
        self.dictionary_mode_button.setProperty("variant", "home-outline")
        self.dictionary_mode_button.clicked.connect(self._open_dictionary_card)
        self.today_learning_time_bar.layout().addSpacing(12)
        self.today_learning_time_bar.layout().addWidget(self.dictionary_mode_button)
        content_layout.addWidget(self.today_learning_time_bar)
        content_layout.addWidget(self.stack)

        shell.addWidget(self.sidebar)
        shell.addWidget(content, stretch=1)
        self.setCentralWidget(root)

        self._root_shell = root
        self.vocabulary_quick_access = VocabularyQuickAccess(root)
        self.vocabulary_quick_access.open_requested.connect(lambda: self._review_section("words"))
        self.vocabulary_quick_access.geometry_changed.connect(
            lambda: QTimer.singleShot(0, self, self._position_vocabulary_quick_access)
        )
        self.vocabulary_quick_access.show()
        self.vocabulary_quick_access.raise_()

        self._switch_page(self.PAGE_HOME)
        self.history_page.refresh_button.clicked.connect(self._refresh_history)
        self.statistics_page.trend_range.currentIndexChanged.connect(self._refresh_statistics)
        self.statistics_page.error_range.currentIndexChanged.connect(self._refresh_statistics)

    def _build_library_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        back = QPushButton("‹  返回文章详情")
        back.setObjectName("CourseLink")
        back.clicked.connect(lambda: self.learning_content_page.shelf.right.setCurrentIndex(0))
        layout.addWidget(back, 0, Qt.AlignLeft)
        detail_card = QFrame()
        detail_card.setObjectName("Card")
        detail_layout = QVBoxLayout(detail_card)
        detail_layout.setContentsMargins(18, 18, 18, 18)
        self.preview_title = QLabel("暂未选择文章")
        self.preview_title.setTextFormat(Qt.PlainText)
        self.preview_title.setWordWrap(True)
        self.preview_title.setProperty("role", "page-title")
        self.preview_title.setStyleSheet("font-size: 22px;")
        self.preview_meta = QLabel("从左侧选择一篇文章，查看详情并开始练习。")
        self.preview_meta.setTextFormat(Qt.PlainText)
        self.preview_meta.setProperty("role", "subtitle")
        self.preview_meta.setWordWrap(True)
        detail_layout.addWidget(self.preview_title)
        detail_layout.addWidget(self.preview_meta)

        action_row = QHBoxLayout()
        self.continue_button = QPushButton("继续练习")
        self.continue_button.setProperty("variant", "primary")
        self.continue_button.clicked.connect(lambda: self._start_selected_article("resume"))
        self.restart_button = QPushButton("从头练习")
        self.restart_button.clicked.connect(lambda: self._start_selected_article("start_over"))
        self.more_button = QToolButton()
        self.more_button.setText("更多")
        self.more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_menu = QMenu(self)
        self.rename_action = QAction("重命名", self)
        self.rename_action.triggered.connect(self._rename_selected_article)
        self.resegment_action = QAction("重新分段", self)
        self.resegment_action.triggered.connect(self._resegment_selected_article)
        self.delete_action = QAction("删除", self)
        self.delete_action.triggered.connect(self._delete_selected_article)
        self.more_menu.addAction(self.rename_action)
        self.more_menu.addAction(self.resegment_action)
        self.more_menu.addSeparator()
        self.more_menu.addAction(self.delete_action)
        self.more_button.setMenu(self.more_menu)
        action_row.addWidget(self.continue_button)
        action_row.addWidget(self.restart_button)
        action_row.addWidget(self.more_button)
        self.proofread_button = QPushButton("重新检测")
        self.proofread_button.setToolTip("使用所选服务检查文章格式、拼写和单词错误")
        self.proofread_button.clicked.connect(self._proofread_selected_article)
        action_row.addWidget(self.proofread_button)
        action_row.addStretch(1)
        detail_layout.addLayout(action_row)

        self.practice_mode_label = QLabel("练习模式")
        self.practice_mode_label.setProperty("role", "subtitle")
        detail_layout.addWidget(self.practice_mode_label)
        self.practice_mode_control = SegmentedControl(
            [("逐句学习", "sentence"), ("连续练习", "continuous")]
        )
        self.practice_mode_control.value_changed.connect(self._set_practice_mode)
        self.preview_content = QTextEdit()
        self.preview_content.setReadOnly(True)
        self.preview_content.viewport().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.preview_content.viewport().installEventFilter(self)
        detail_layout.addWidget(self.preview_content, stretch=1)
        layout.addWidget(detail_card, stretch=1)
        return page

    def _back_to_parent(self):
        if self.stack.currentWidget() is self.learning_content_page:
            self.learning_content_page.show_list()
        elif self.stack.currentWidget() is self.history_page:
            self._switch_page(self.PAGE_PERFORMANCE)
        elif self.stack.currentWidget() is self.statistics_page:
            self._show_statistics()
        else:
            self._show_special_practice()

    def _sync_navigation(self):
        index = self.stack.currentIndex()
        page = self.stack.currentWidget()
        parents = {
            self.vocabulary_page: self.PAGE_SPECIAL_PRACTICE,
            self.fsrs_review_page: self.PAGE_SPECIAL_PRACTICE,
            self.statistics_page: self.PAGE_STATISTICS,
            self.history_page: self.PAGE_STATISTICS,
        }
        active = parents.get(page, index)
        in_shelf = page is self.learning_content_page and page.content_stack.currentWidget() is page.shelf
        self.page_back.setVisible(page in parents or in_shelf)
        if in_shelf:
            self.page_back.setText("‹  我的文章")
        if page in parents:
            parent = "统计明细" if page is self.history_page else self.nav_buttons[active].text()
            self.page_back.setText("‹  " + parent)
        self.history_link.setVisible(page is self.statistics_page)
        if page is self.statistics_page:
            self.page_title.setText("统计明细")
        elif index in (self.PAGE_LEARNING_CONTENT, self.PAGE_COURSES, self.PAGE_SPECIAL_PRACTICE, self.PAGE_STATISTICS):
            self.page_title.setText(self.nav_buttons[index].text())
        else:
            self.page_title.clear()
        self.page_title.setVisible(bool(self.page_title.text()))
        for button_index, button in self.nav_buttons.items():
            button.setProperty("active", "true" if button_index == active else "false")
            button.style().unpolish(button)
            button.style().polish(button)

    def _switch_page(self, index: int) -> None:
        if index == self.PAGE_SETTINGS:
            self._show_settings()
            return
        unchanged = self.stack.currentIndex() == index
        self.stack.setCurrentIndex(index)
        self.sidebar.setVisible(self.stack.currentWidget() not in {self.practice_view, self.sentence_practice_view})
        if unchanged:
            self._sync_navigation()
            self._update_vocabulary_quick_access_visibility()
        if index == self.PAGE_HOME:
            self._refresh_home_content()
            self._refresh_daily_learning()
        elif index == self.PAGE_COURSES:
            self.course_page.reload(resume=True)
        elif index == self.PAGE_VOCABULARY:
            self._refresh_vocabulary_page()
        elif index == self.PAGE_SPECIAL_PRACTICE:
            self._refresh_special_practice_page()
            self.special_practice_page.verticalScrollBar().setValue(0)
        elif index == self.PAGE_STATISTICS:
            self._refresh_study_overview()
        elif index == self.PAGE_PERFORMANCE:
            self._refresh_statistics()
        elif index == self.PAGE_HISTORY:
            self._refresh_history()

    def _learning_page_changed(self, _index:int) -> None:
        self._sync_navigation()
        self._update_vocabulary_quick_access_visibility()
        self._update_learning_time_visibility_control()
        if self.stack.currentWidget() not in {self.practice_view,self.sentence_practice_view,self.word_learning_page,self.fsrs_review_page} and not self._reading_is_active():
            self._handle_learning_update(self.context.learning_time_tracker.stop())
            if self.stack.currentWidget() is not self.home_page:
                self._refresh_daily_learning()
            if self._active_speech_control is self.reading_page.speech_controls:
                self.audio_playback.stop()

    def _update_learning_time_visibility_control(self) -> None:
        if not hasattr(self, "today_learning_time_bar"):
            return
        self.today_learning_time_bar.set_hide_control_visible(
            self.stack.currentWidget() in {self.practice_view, self.sentence_practice_view}
        )

    def _update_vocabulary_quick_access_visibility(self) -> None:
        if not hasattr(self,"vocabulary_quick_access"):
            return
        focus_pages = {
            self.practice_view, self.sentence_practice_view, self.word_learning_page,
            self.fsrs_review_page, self.vocabulary_page,
            self.special_practice_page, self.statistics_page, self.study_overview,
            self.course_page, self.history_page, self.learning_content_page,
        }
        self.vocabulary_quick_access.set_shortcut_visible(
            self.stack.currentWidget() not in focus_pages and not self._reading_is_active()
        )
        QTimer.singleShot(0, self, self._position_vocabulary_quick_access)

    def _pause_learning(self, *, count_elapsed=True) -> None:
        self._handle_learning_update(self.context.learning_time_tracker.stop(count_elapsed=count_elapsed))
        self._refresh_daily_learning()

    def _track_learning_activity(self, event_type: str) -> None:
        if self._settings_pause is not None:
            return
        card = getattr(self, "dictionary_card", None)
        if self._lookup_view is not None or (card is not None and card.isActiveWindow()):
            # A translation or speech callback from the main view may arrive during lookup.
            return
        page = self.stack.currentWidget()
        if page in (self.practice_view, self.sentence_practice_view) and page.notebook.editor.hasFocus():
            return
        if page is self.practice_view and self.practice_view.session and self.practice_view.session.is_paused:
            return
        if (page is self.sentence_practice_view and self.sentence_practice_view.learning
                and self.sentence_practice_view.learning.state == SentenceLearningState.MANUAL_PAUSED):
            return
        if self._reading_is_active():
            sentence = self.reading_page.current_sentence
            update = self.context.learning_time_tracker.activity(
                event_type, related_article_id=sentence.article_id, related_sentence_id=sentence.id
            )
            self._handle_learning_update(update)
            return
        if page not in {self.practice_view, self.sentence_practice_view, self.word_learning_page}:
            return
        if self.current_course_session is not None and page is self.sentence_practice_view:
            if self.sentence_practice_view.learning is not None:
                self.current_course_session.sync_index(self.sentence_practice_view.learning.current_index)
            bookmark = None
            if event_type == "typing_activity" and not page.extra_typing:
                item_stable_key = self.current_course_session.current_item_stable_key
                if item_stable_key and self.current_course_session.mark_item_started(item_stable_key):
                    try:
                        self.context.course_progress_service.start_item(
                            self.current_course_session.course_id,
                            item_stable_key,
                        )
                        bookmark = {"course": self.current_course_session.course_stable_key,
                                    "lesson": self.current_course_session.lesson_stable_key}
                    except Exception as exc:
                        self._handle_course_state_error("开始课程句子失败", item_stable_key, exc)
            update = self.context.learning_time_tracker.activity(f"course_{event_type}", metadata=bookmark)
            self._handle_learning_update(update)
            return
        if page is self.word_learning_page:
            context = self.word_learning_page.current_context
            article_id = context.article_id if context else None
        else:
            article_id = self.current_material.article_id if self.current_material else None
        sentence = self.sentence_practice_view.current_sentence if page is self.sentence_practice_view else None
        entry = self.word_learning_page.entry if page is self.word_learning_page else None
        update = self.context.learning_time_tracker.activity(
            event_type, related_article_id=article_id, related_sentence_id=sentence.id if sentence else None,
            related_vocabulary_id=entry.id if entry else None,
        )
        self._handle_learning_update(update)

    def _track_fsrs_learning_activity(self, event_type: str, vocabulary_id: object) -> None:
        if self._settings_pause is not None:
            return
        item = self.fsrs_review_page.current
        article_id = item.context.article_id if item and item.context else None
        update = self.context.learning_time_tracker.activity(event_type, related_article_id=article_id, related_vocabulary_id=int(vocabulary_id) if vocabulary_id else None)
        self._handle_learning_update(update)

    def _tick_learning_time(self) -> None:
        if self._settings_pause is not None:
            return
        tracker = self.context.learning_time_tracker
        active = tracker.active
        self._handle_learning_update(tracker.tick())
        now = datetime.now()
        if now.date() != self._dashboard_day or active:
            self._refresh_daily_learning()
        if now.replace(second=0, microsecond=0) != self._task_minute:
            self._task_minute = now.replace(second=0, microsecond=0)
            if self.stack.currentWidget() is self.home_page:
                self._refresh_home_tasks()
            elif self.stack.currentWidget() is self.vocabulary_page:
                self._refresh_review_banner()
            elif self.stack.currentWidget() is self.special_practice_page:
                self._refresh_special_practice_page()
            elif self.stack.currentWidget() is self.study_overview and self._summary_day != self.daily_study.today():
                self._refresh_study_overview()
            elif self.stack.currentWidget() is self.fsrs_review_page and self._review_day:
                page = self.fsrs_review_page
                if self._review_day != self.daily_study.today():
                    self._start_fsrs_review(self._review_scope_key)
                elif self._review_scope_key != "extra" and not page.current and page.state and page.state.deferred:
                    scope = self._book_scope(self._review_scope_key)
                    state, _ = self.daily_study.review(self.settings, scope=scope)
                    if state != page.state:
                        page.refresh_counts(state)
                        page._load_current()

    def _handle_learning_update(self,update) -> None:
        if not update:return
        for minutes in update.milestones:
            if self.settings.checkin_animation_enabled:self.daily_learning_card.play_milestone(minutes,self.settings.reduce_motion)
        for achievement in update.achievements:
            self.daily_learning_card.play_achievement(achievement,self.settings.reduce_motion)
        if self.settings.health_reminders_enabled and update.reminders:
            minutes=update.reminders[-1]
            message={120:"今天已累计学习两小时，建议起身活动并让眼睛休息。",180:"今天已经学习三小时，建议安排较长休息。",240:"今天的学习量已经很充足，建议结束学习并充分休息。"}[minutes]
            QMessageBox.information(self,"学习健康提醒",message)

    def _refresh_daily_learning(self) -> None:
        repository = self.context.learning_repository
        today = datetime.now().date()
        if getattr(self, "_dashboard_day", None) != today:
            repository.refresh_profile(today)
            self._dashboard_day = today
        if self.stack.currentWidget() is self.home_page:
            dashboard = repository.dashboard(self._dashboard_day)
            seconds = dashboard.effective_seconds
            self.home_page.update_dashboard(
                dashboard, self.settings.daily_learning_goal_minutes,
                repository.weekly_effective_seconds(self._dashboard_day),
            )
        else:
            seconds = repository.effective_seconds(self._dashboard_day)
        pending = self.context.learning_time_tracker.pending_effective_seconds(self._dashboard_day)
        self.today_learning_time_bar.set_seconds(seconds + pending)

    def _refresh_home_content(self) -> None:
        self.home_page.update_content(*self.home_learning.targets())
        self._refresh_home_tasks()

    def _refresh_home_tasks(self) -> None:
        self._task_minute = datetime.now().replace(second=0, microsecond=0)
        state, _ = self.daily_study.review(self.settings)
        lessons, week = self.daily_study.week(state)
        self.home_page.update_tasks(state, lessons, week, self.daily_study.today().weekday())
        self.special_practice_page.set_review_state(state)

    def _resume_target(self, target: LearningTarget | None) -> None:
        if target is None:
            self._show_library()
        elif target.kind == "course":
            if target.lesson_id:
                self._start_course_lesson(target.course_id, target.lesson_id, "recommended")
            else:
                self._show_courses()
                self.course_page.show_course(target.course_id)
        elif target.kind == "reading":
            self._open_reading_article(target.article_id, restart=not target.resumable)
        else:
            try:
                material = self.context.practice_service.load_practice_material(
                    target.article_id, sentence_mode=self.settings.sentence_learning_enabled,
                )
            except ValueError as exc:
                self._refresh_home_content()
                QMessageBox.information(self, "无法继续练习", str(exc))
                return
            self._persist_current_practice()
            self._begin_practice(material)

    def eventFilter(self, watched, event) -> bool:
        if watched is getattr(self, "dictionary_card", None) and event.type() == QEvent.Type.WindowActivate:
            self._pause_for_dictionary()
        if (watched is self.preview_content.viewport() and event.type() == QEvent.MouseButtonDblClick
                and event.button() == Qt.LeftButton):
            QTimer.singleShot(0, self, lambda: self._lookup_browser(self.preview_content))
        if watched is self.preview_content.viewport() and event.type()==QEvent.Type.ContextMenu:
            self._show_article_preview_menu(event.pos())
            return True
        return super().eventFilter(watched,event)

    def _system_theme_changed(self, _scheme) -> None:
        if self.settings.theme == "system":
            apply_theme(self, "system")
            self.practice_view.apply_settings(self.settings)
            self.sentence_practice_view.apply_settings(self.settings)
            if hasattr(self, "dictionary_card"):
                self.dictionary_card.setStyleSheet(self.styleSheet())
                self.dictionary_card.quick.refresh_colors()

    def _apply_settings(self) -> None:
        apply_theme(self, self.settings.theme, font_size=14)
        if hasattr(self, "dictionary_card"):
            self.dictionary_card.setStyleSheet(self.styleSheet())
            self.dictionary_card.quick.refresh_colors()
        self.practice_view.apply_settings(self.settings)
        self.sentence_practice_view.preferred_speed = self.context.settings_service.get_sentence_speed()
        self.sentence_practice_view.apply_settings(self.settings)
        self.settings_page.load_settings(self.settings)
        self.preview_content.setStyleSheet(f"font-size: {max(14, self.settings.font_size - 1)}px;")
        self.practice_mode_control.set_value("sentence" if self.settings.sentence_learning_enabled else "continuous")
        self.context.learning_time_tracker.configure(self.settings.learning_idle_timeout_seconds,self.settings.health_reminders_enabled)
        if hasattr(self,"daily_learning_card"):self._refresh_daily_learning()

    def _set_practice_mode(self, mode: str) -> None:
        enabled = mode == "sentence"
        if enabled == self.settings.sentence_learning_enabled:
            return
        self.settings = self.context.settings_service.save_settings(
            replace(self.settings, sentence_learning_enabled=enabled)
        )
        self.settings_page.load_settings(self.settings)

    def _show_library(self, scope="all") -> None:
        if self._reading_is_active():
            self.audio_playback.stop()
            self._handle_learning_update(self.context.learning_time_tracker.stop())
        self.learning_content_page.show_list(scope)
        self._reload_articles()
        self._switch_page(self.PAGE_LEARNING_CONTENT)

    def _return_to_articles(self):
        page = self.learning_content_page
        self.audio_playback.stop()
        self._handle_learning_update(self.context.learning_time_tracker.stop())
        page.content_stack.setCurrentWidget(page.origin)
        self._reload_articles()
        self._switch_page(self.PAGE_LEARNING_CONTENT)

    def _show_special_practice(self) -> None:
        self._switch_page(self.PAGE_SPECIAL_PRACTICE)

    def _show_courses(self) -> None:
        if self._reading_is_active():
            self.audio_playback.stop()
            self._handle_learning_update(self.context.learning_time_tracker.stop())
        self._switch_page(self.PAGE_COURSES)

    def _show_chinese_typing(self) -> None:
        self._show_library("chinese")

    def _reading_is_active(self) -> bool:
        return bool(
            hasattr(self, "reading_page")
            and self.stack.currentWidget() is self.learning_content_page
            and self.learning_content_page.content_stack.currentWidget() is self.reading_page
            and self.reading_page.current_sentence
        )

    def _show_reading(self) -> None:
        self._show_library("reading")

    def _add_article(self, mode):
        {"typing": self._import_articles, "reading": self._import_reading_article,
         "chinese": self._import_chinese_article}[mode]()

    def _launch_article(self, key: int, mode: str, restart: bool):
        if mode == "reading":
            self._open_reading_article(key, restart=restart)
        else:
            self._select_article(key)
            self._start_selected_article("start_over" if restart else "resume")

    def _article_menu(self, key, button):
        page = self.learning_content_page
        entry = page.catalog.entries[key]
        self._select_article(key)
        menu = QMenu(self)

        def open_detail(preview=False):
            mode = (page.shelf.mode if page.content_stack.currentWidget() is page.shelf
                    else entry.progress(page.catalog.filters.value()).mode)
            page.show_detail(key, mode)
            if preview:
                self.preview_content.setPlainText(entry.article.full_text)
                page.shelf.right.setCurrentWidget(self.library_page)

        if page.content_stack.currentWidget() is page.catalog:
            menu.addAction("文章详情", lambda: open_detail())
        menu.addAction("查看全文", lambda: open_detail(preview=True))
        menu.addSeparator()
        for progress in (entry.reading, entry.typing):
            if progress:
                name = {"typing": "英文跟打", "reading": "英文精读", "chinese": "中文打字"}[progress.mode]
                menu.addAction(name, lambda checked=False, p=progress: self._launch_article(key, p.mode, p.done))
        menu.addSeparator()
        menu.addAction(self.rename_action)
        if entry.typing.mode == "typing":
            menu.addAction(self.resegment_action)
            menu.addAction("重新检测", self._proofread_selected_article)
        menu.addAction(self.delete_action)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(button.mapToGlobal(button.rect().bottomLeft()))

    def _import_reading_article(self) -> None:
        dialog = ReadingImportDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            article = self.reading_controller.service.import_article(
                dialog.title_input.text(), dialog.text_input.toPlainText(), dialog.source_input.text()
            )
            self.learning_content_page.show_list("reading")
            self._reload_articles(preferred_article_id=article.id)
            self._open_reading_article(article.id)
        except ValueError as exc:
            QMessageBox.information(self, "无法开始精读", str(exc))

    def _open_reading_article(self, article_id: int, *, restart: bool = False) -> None:
        self._persist_current_practice()
        page = self.learning_content_page
        page.origin = page.shelf if self.stack.currentWidget() is page and page.content_stack.currentWidget() is page.shelf else page.catalog
        page.content_stack.setCurrentWidget(self.reading_page)
        self._switch_page(self.PAGE_LEARNING_CONTENT)
        try:
            self.reading_controller.open_article(article_id, restart=restart)
            self._update_vocabulary_quick_access_visibility()
        except ValueError as exc:
            self._return_to_articles()
            QMessageBox.information(self, "无法打开文章", str(exc))

    def _start_reading_typing(self, article_id: int) -> None:
        self._return_to_articles()
        self.learning_content_page.show_detail(article_id, "typing")
        material = self.context.practice_service.load_practice_material(
            article_id, sentence_mode=self.settings.sentence_learning_enabled,
        )
        self._begin_practice(material)

    def _reading_network_wait(self) -> None:
        if self._reading_is_active():
            self._handle_learning_update(self.context.learning_time_tracker.suspend_for_network())

    def _reading_cache_updated(self, sentence_hash: str) -> None:
        sentence = self.sentence_practice_view.current_sentence
        if sentence and sentence.sentence_hash == sentence_hash and self._can_reveal_sentence_translation(sentence):
            cached = self.context.translation_service.get(sentence_hash)
            if cached:
                self.sentence_practice_view.show_translation(cached)

    def _collect_reading_word(self, text: str, start: int, end: int) -> None:
        sentence = self.reading_page.current_sentence
        if sentence is None:
            return
        try:
            result = self.context.vocabulary_learning_service.collect(
                text, sentence=sentence.normalized_text, article_id=sentence.article_id,
                article_sentence_id=sentence.id, start_offset=start, end_offset=end,
                typing_target_count=self.settings.vocabulary_typing_count,
            )
        except ValueError as exc:
            QMessageBox.information(self, "收藏单词", str(exc))
            return
        self._reactivate(result)
        self._show_vocabulary_added(result.context.practice_word, self._vocabulary_collection_message(result))
        self._refresh_vocabulary_page()
        self._track_learning_activity("meaning_revealed")
        self._enrich_collection(result)

    def _show_vocabulary(self) -> None:
        self._switch_page(self.PAGE_VOCABULARY)

    def _leave_word_learning(self) -> None:
        if self.current_course_session is not None:
            self.stack.setCurrentWidget(self.sentence_practice_view)
            self.sidebar.hide()
            return
        if self.current_course_return is not None:
            course_id, lesson_id = self.current_course_return
            self.current_course_return = None
            self._show_courses()
            self.course_page.show_lesson(course_id, lesson_id)
            return
        self._show_vocabulary()

    def _book_scope(self, key):
        if key == "all":
            return None
        rows = self._current_vocabulary_rows() if key == "filtered" else self.books.rows(key, status="active")
        return BookScope(r for r in rows if r["status"] != "mastered")

    def _refresh_review_banner(self):
        scope = self._book_scope(self.vocabulary_page.review_scope.currentData())
        state, _ = self.daily_study.review(self.settings, scope=scope)
        self.vocabulary_page.set_review_state(state)

    def _start_book_review(self):
        self._start_fsrs_review(self.vocabulary_page.review_scope.currentData())

    def _start_extra_review(self):
        # Special practice can also introduce today's new words.
        self._start_fsrs_review("extra")

    def _start_fsrs_review(self, key="all"):
        self.books = WordBooks(self.context)
        page = self.fsrs_review_page
        with QSignalBlocker(page.scope):
            page.scope.clear()
            page.scope.addItem("全部单词本","all")
            for book,title in self.books.books.items():
                if book != "all":
                    page.scope.addItem(title,book)
            if key == "filtered":
                page.scope.addItem("当前列表 · " + self.vocabulary_page.book_title.text(),key)
            if key == "extra":
                page.scope.addItem("专项练习 · 含今日新词",key)
            page.scope.setCurrentIndex(max(0,page.scope.findData(key)))
        key = self._review_scope_key = page.scope.currentData()
        self._review_day = self.daily_study.today()
        state, items = self.daily_study.review(
            self.settings, start=True, scope=None if key == "extra" else self._book_scope(key), extra=key == "extra")
        self.stack.setCurrentWidget(page)
        self.sidebar.show()
        page.load_queue(items, state=state, books=self.books, adaptive=AdaptiveReview(self.daily_study))

    def _finish_review(self):
        page = self.fsrs_review_page
        if page.state and page.state.available:
            self._start_fsrs_review(self._review_scope_key)
        else:
            self._show_special_practice()

    def _review_section(self, section):
        if section != "review":
            self.vocabulary_page.set_section(section)
            self._show_vocabulary()

    def _stop_review_audio(self):
        self._review_audio_task = None
        if self._active_speech_control is self.fsrs_review_page:
            self._active_speech_text = ""
            self._active_speech_control = None
            self.audio_playback.stop()

    def _play_review_word(self):
        page = self.fsrs_review_page
        item = page.current
        if not item or self.stack.currentWidget() is not page:
            return
        self._stop_review_audio()
        self.audio_playback.stop()
        self._active_speech_control = page
        self._active_course_activity_ref = None
        if item.entry.normalized_word == item.target_word.casefold():
            self._play_word_from_learning(replace(item.entry, display_word=item.target_word), item.context, page)
        else:
            self._request_speech(item.target_word, self.settings.tts_speed, page)

    def _request_review_gloss(self, context_id):
        page = self.fsrs_review_page
        if (not self.settings.review_auto_gloss or self.stack.currentWidget() is not page
                or page.gloss or not page.current or page.source.context_id != context_id):
            return
        ctx = self.context.vocabulary_learning_service.source_context(context_id)
        if not ctx or ctx.is_manual or not page.sentence or not page.pattern.search(page.sentence):
            return
        if self._start_context_gloss(ctx, page.sentence, origin="review") == "查询中…":
            page.meaning.setText("正在补充本句词义…")

    def _refresh_book_gloss(self, context_id):
        ctx = self.context.vocabulary_learning_service.source_context(context_id)
        if not ctx or ctx.is_manual:
            self.vocabulary_page.set_status_message("没有可更新的来源，手动填写的释义会保留。")
            return
        status = self._start_context_gloss(ctx, ctx.source_sentence, origin="book")
        self.vocabulary_page.set_status_message({
            "未配置": "请在设置中配置单词查询密钥。",
            "查询中…": "正在按原句查询 " + ctx.source_word + "…",
        }.get(status, "这次无法查询，请检查原句或稍后重试。"))

    def _request_inline_gloss(self, word, force=False):
        view = self.sentence_practice_view
        review = view.review
        if (not review.isVisible() or review.paragraph or not view.current_sentence
                or view.current_sentence.text != review.source or not word.here or word.mastered
                or not any(item is word for item in review.words)):
            return
        if not force and (word.meaning or not self.settings.vocabulary_auto_enrich):
            return
        try:
            service = self.context.vocabulary_learning_service
            if not word.context_id:
                # A star can belong to another sentence in the same book. Only an
                # explicit request adds this new source to the existing entry.
                if not force:
                    return
                current = view.current_sentence
                item = self._current_course_capability_item() if self.current_course_session else None
                if self.current_course_session and (not item or item.text != review.source):
                    return
                result = service.collect(word.text, sentence=current.normalized_text,
                    article_id=current.article_id, article_sentence_id=current.id,
                    start_offset=word.start, end_offset=word.end, content_ref=item.ref if item else None,
                    typing_target_count=self.settings.vocabulary_typing_count)
                word.context_id = result.context.id
            ctx = service.source_context(word.context_id)
            if not ctx or lemma(ctx.source_word) != lemma(word.text):
                return
            if ctx.is_manual:
                review.update_gloss(word, "手动释义", ctx.contextual_meaning_zh)
                return
            if not force and (known := clean_meaning(ctx.contextual_meaning_zh, ctx.source_word)):
                review.update_gloss(word, meaning=known)
                return
            if " ".join(ctx.source_sentence.split()) != " ".join(review.source.split()):
                return
            status = self._start_context_gloss(ctx, ctx.source_sentence, origin="refresh" if force else "star")
            review.update_gloss(word, status)
        except Exception as exc:
            self._logger.warning("Could not request inline gloss: %s", type(exc).__name__)
            review.update_gloss(word, "右键重试")

    def _start_context_gloss(self, ctx, sentence, *, origin):
        """Share a pending request for the same source between practice and today's review."""
        context_id, word = ctx.id, ctx.source_word
        refresh = origin in ("refresh", "book")
        if (not context_id or not sentence or len(sentence) > 500 or not word or " " in word
                or not word_pattern(word).search(sentence) or (ctx.source_sentence or ctx.example_en) != sentence):
            return "暂无释义"
        if context_id in self._review_gloss_tasks:
            return "查询中…"
        if (ctx.vocabulary_entry_id, "ai") in self._enrichment_loading:
            return "右键重试"
        try:
            provider = text_provider(self.context, self.settings, "word", DeepSeekWordExplanationProvider)
        except Exception:
            return "未配置"
        task = VocabularyTask(lambda: provider.explain(word=word, lemma=word, sentence=sentence, dictionary_summary=[]))
        self._review_gloss_tasks[context_id] = task

        def finished(result):
            if self._review_gloss_tasks.get(context_id) is not task:
                return
            del self._review_gloss_tasks[context_id]
            saved = None
            allowed = (self.settings.review_auto_gloss if origin == "review"
                       else refresh or self.settings.vocabulary_auto_enrich)
            if result and allowed:
                try:
                    saved = self.context.vocabulary_learning_service.cache_review_gloss(
                        context_id, word, sentence, result, save_details=origin != "review",
                        replace_meaning=ctx.contextual_meaning_zh if refresh else None)
                except Exception as exc:
                    self._logger.warning("Unable to cache word gloss: %s", type(exc).__name__)
            if saved:
                self._refresh_vocabulary_page()
                self._refresh_open_word_details(ctx.vocabulary_entry_id, context_id)
            self._update_word_enrichment_status(ctx.vocabulary_entry_id, context_id)
            self._display_context_gloss(context_id, saved)
            if origin == "book" and self.vocabulary_page.isVisible():
                self.vocabulary_page.set_status_message(
                    f"已更新 {word} 的本句释义" if saved else f"{word} 未能更新，原释义已保留。")

        task.signals.completed.connect(finished)
        task.signals.failed.connect(lambda _error: finished(None))
        self._thread_pool.start(task)
        return "查询中…"

    def _display_context_gloss(self, context_id, saved):
        meaning = saved.contextual_meaning_zh if saved else ""
        self.fsrs_review_page.refresh_gloss(context_id, meaning, saved.contextual_part_of_speech if saved else "")
        review = self.sentence_practice_view.review
        if not review.isVisible() or review.paragraph:
            return
        for word in review.words:
            if word.context_id == context_id and word.here and not word.mastered:
                review.update_gloss(word, "" if meaning else "右键重试", meaning)
                break

    def _review_updated(self):
        self._refresh_home_tasks()
        self._refresh_review_banner()
        page = self.fsrs_review_page
        if self._review_scope_key == "extra":
            state = self.daily_study.review(self.settings, extra=True)[0]
            page.refresh_counts(replace(state, rated=page.state.rated + int(page._busy), started=True))
        else:
            state, _ = self.daily_study.review(self.settings,scope=self._book_scope(self._review_scope_key))
            page.refresh_counts(state)

    def _defer_fsrs_card(self, card_id: int) -> None:
        self.context.fsrs_review_service.defer(card_id)
        self._review_updated()

    def _show_history(self) -> None:
        self._switch_page(self.PAGE_HISTORY)

    def _show_statistics(self) -> None:
        self._switch_page(self.PAGE_STATISTICS)

    def _refresh_study_overview(self):
        self._summary_day = self.daily_study.today()
        state, _ = self.daily_study.review(self.settings)
        self.study_overview.display(self.context.statistics_service.study_summary(
            self.study_overview.period.value(), self.daily_study, state))

    def _show_settings(self) -> None:
        if self._settings_pause is not None:
            return
        if self.sentence_practice_view.listening.mode:
            self.sentence_practice_view.listening.interrupt()
        self._settings_pause = SettingsPause(self)
        self._settings_pause.start()
        self.settings_page.load_settings(self.settings)
        try:
            self.settings_page.set_api_key_status(mask_api_key(self.context.credential_store.get()))
        except Exception:
            self.settings_page.set_api_key_status("读取失败")
        try:
            self.settings_page.set_tts_api_key_status(mask_secret(self.context.tts_credential_store.get()))
        except Exception:
            self.settings_page.set_tts_api_key_status("读取失败")
        try:
            self.settings_page.openai_status.setText(mask_secret(self.context.openai_credential_store.get()))
        except Exception:
            self.settings_page.openai_status.setText("读取失败")
        self._refresh_voice_cache()
        self.settings_dialog.present()

    def _settings_closed(self, _result):
        pause, self._settings_pause = self._settings_pause, None
        if self._preview_audio is not None:
            self._preview_audio.stop()
        if pause:
            pause.finish()

    def _refresh_voice_cache(self):
        try:
            stats = self.context.tts_service.stats()
            self.settings_page.set_tts_cache_stats(stats.file_count, stats.total_size_bytes)
        except Exception:
            self.settings_page.tts_cache_label.setText("暂时无法读取缓存")

    def _reload_articles(self, preferred_article_id: int | None = None) -> None:
        self.articles = self.context.article_library.list_articles()
        self.history_page.populate_articles(self.articles)
        self._select_article(preferred_article_id or self._preview_id)
        self.learning_content_page.reload(self.articles)

    def _select_article(self, key):
        row = next((i for i, a in enumerate(self.articles) if a.id == key), 0 if self.articles else -1)
        self._preview_id = self.articles[row].id if row >= 0 else None
        self._update_preview(row)

    def _refresh_history(self) -> None:
        completed_filter = self.history_page.completed_filter.currentData()
        rows = self.context.history_service.list_history(
            article_id=self.history_page.article_filter.currentData(),
            practice_type=self.history_page.practice_type_filter.currentData(),
            date_range=self.history_page.range_filter.currentData(),
            date_from=self.history_page.start_date.date().toPython(),
            date_to=self.history_page.end_date.date().toPython(),
            completed=completed_filter,
            order_by=self.history_page.sort_filter.currentData(),
            descending=self.history_page.desc_checkbox.isChecked(),
            valid_only=self.history_page.valid_only_checkbox.isChecked(),
        )
        self.history_page.populate_history(rows)

    def _refresh_statistics(self) -> None:
        overview = self.context.statistics_service.overview()
        self.statistics_page.populate_overview(overview)
        trends = self.context.statistics_service.trend_data(self.statistics_page.trend_range.currentData())
        self.statistics_page.populate_trends(trends)
        analysis = self.context.statistics_service.error_analysis(self.statistics_page.error_range.currentData())
        self.statistics_page.populate_error_analysis(analysis)

    def _refresh_special_practice_page(self) -> None:
        page = self.special_practice_page
        if self.stack.currentWidget() is not page:
            return
        self._refresh_home_tasks()
        books = WordBooks(self.context)
        page.set_counts(books.counts["all"], len(self.vocabulary_page.sentence_service.list_sentences()),
                        len(self.vocabulary_page.notes_page.store.topics()),
                        self.context.special_practice_service.practice_choices())
        if page.saved_button.isChecked():
            page.populate_saved_sets(self.context.special_practice_service.list_saved_sets())

    def _visit_word_source(self, course_id, lesson_id):
        self._show_courses()
        self.course_page.show_lesson(course_id, lesson_id)

    def _refresh_vocabulary_page(self) -> None:
        self.vocabulary_page.refresh_sentences()
        self.books = WordBooks(self.context)
        self.sentence_practice_view.review.sense_for = self.books.sense_for
        self.vocabulary_page.refresh_books(self.books, self.current_vocabulary_article_id)
        self._refresh_review_banner()
        card = getattr(self, "dictionary_card", None)
        if card and card.isVisible():
            card.sync_books(self.books)

    def _selected_article_id(self) -> int | None:
        return self._preview_id

    def _update_preview(self, row: int) -> None:
        if row < 0 or row >= len(self.articles):
            self.preview_title.setText("暂未选择文章")
            self.preview_meta.setText("从左侧选择一篇文章，查看详情并开始练习。")
            self.preview_content.setPlainText("导入一篇英文 TXT，开始第一次练习")
            self.current_vocabulary_article_id=None; self.vocabulary_page.set_article_available(False)
            self.proofread_button.setText("重新检测")
            self.proofread_button.setEnabled(False)
            self.practice_mode_control.setEnabled(True)
            self.practice_mode_control.set_value(
                "sentence" if self.settings.sentence_learning_enabled else "continuous"
            )
            self.practice_mode_label.setText("练习模式")
            return
        article = self.articles[row]
        chinese_typing = is_chinese_typing_text(article.full_text)
        imported = article.imported_at.strftime("%Y-%m-%d %H:%M") if article.imported_at else "暂无"
        last_practiced = article.last_practiced_at.strftime("%Y-%m-%d %H:%M") if article.last_practiced_at else "暂无"
        self.preview_title.setText(article.title)
        if chinese_typing:
            count = count_cjk_characters(article.full_text)
            content_meta = f"正文长度：{article.character_count} · 汉字数：{count} · 整篇单段"
            progress_meta = "已完成" if article.completed_section_count else f"当前进度：{article.current_character_index}/{article.character_count} 字符"
        else:
            content_meta = f"总字数：{article.character_count} · 单词数：{article.word_count} · 分段数：{article.section_count}"
            progress_meta = f"完成进度：{article.completed_section_count}/{article.section_count} 段"
        self.preview_meta.setText(
            f"导入时间：{imported}\n"
            f"最近练习：{last_practiced}\n"
            f"{content_meta}\n"
            f"{progress_meta}\n"
            f"来源：{article.original_filename or '手动粘贴'}"
        )
        self.preview_meta.setToolTip(article.source_path)
        self.preview_content.setPlainText(article.full_text[:3500])
        self.resegment_action.setVisible(not chinese_typing)
        self.proofread_button.setVisible(not chinese_typing)
        self.current_vocabulary_article_id=article.id; self.vocabulary_page.set_article_available(True)
        proofreading = article.id in self._proofreading_article_ids
        self.proofread_button.setText("检测中…" if proofreading else "重新检测")
        self.proofread_button.setEnabled(not proofreading)
        self.practice_mode_control.setEnabled(not chinese_typing)
        self.practice_mode_control.set_value(
            "continuous"
            if chinese_typing
            else ("sentence" if self.settings.sentence_learning_enabled else "continuous")
        )
        self.practice_mode_label.setText("中文打字 · 整篇连续练习" if chinese_typing else
                                         "英文跟打 · " + ("逐句学习" if self.settings.sentence_learning_enabled else "连续练习"))

    def _show_article_preview_menu(self,position) -> None:
        if self.current_vocabulary_article_id is None:return
        menu,add_action=self._build_article_preview_menu()
        selected=menu.exec(self.preview_content.viewport().mapToGlobal(position))
        if selected is add_action:
            self._collect_preview_selected_word()

    def _build_article_preview_menu(self):
        menu=self.preview_content.createStandardContextMenu()
        if menu.actions():menu.addSeparator()
        add_action=menu.addAction("加入生词本")
        add_action.setEnabled(bool(self.preview_content.textCursor().selectedText().strip()))
        return menu,add_action

    def _show_current_article_words(self) -> None:
        if self.current_vocabulary_article_id is None:return
        self.vocabulary_page.show_words()
        self.vocabulary_page.shelf.select("all")
        index=self.vocabulary_page.scope_combo.findData("article")
        self.vocabulary_page.scope_combo.setCurrentIndex(index)
        self._show_vocabulary()

    def _collect_preview_selected_word(self) -> None:
        article_id=self.current_vocabulary_article_id
        cursor=self.preview_content.textCursor()
        selected=cursor.selectedText().replace("\u2029","\n").strip()
        if article_id is None or not selected:
            return
        article=self.context.article_library.get_article(article_id)
        if article is None:
            return
        start=cursor.selectionStart(); end=cursor.selectionEnd()
        sentence=""; local_start=start
        for segment in SentenceSegmentationService().split(article.full_text):
            if segment.start_offset<=start<segment.end_offset:
                sentence=segment.normalized_text
                local_start=start-segment.start_offset
                break
        try:
            result=self.context.vocabulary_learning_service.collect(
                selected,
                sentence=sentence,
                article_id=article_id,
                start_offset=local_start,
                end_offset=local_start+len(selected),
                typing_target_count=self.settings.vocabulary_typing_count,
            )
        except ValueError as exc:
            QMessageBox.information(self,"收藏单词",str(exc))
            return
        message=self._vocabulary_collection_message(result)
        self._show_vocabulary_added(result.context.practice_word,message)
        self._refresh_vocabulary_page()
        self._enrich_collection(result)

    def _start_vocabulary_row(self,row) -> None:
        entry_id=row.get("id")
        if not entry_id:
            source=row.get("source_sentence","") or ""; local=max(source.find(row["display_word"]),0)
            collected=self.context.vocabulary_learning_service.collect(row["display_word"],sentence=source,article_id=self.current_vocabulary_article_id,start_offset=local,end_offset=local+len(row["display_word"]),typing_target_count=self.settings.vocabulary_typing_count)
            entry_id=collected.entry.id; self._refresh_vocabulary_page()
        if entry_id:self._open_word_learning(int(entry_id))

    def _import_articles(self) -> None:
        file_paths, _ = QFileDialog.getOpenFileNames(self, "导入 TXT 文章", "", "文本文件 (*.txt)")
        if not file_paths:
            return
        messages = []
        proofreading_ids = []
        imported = []
        for file_path in file_paths:
            try:
                document = read_text_file(file_path)
            except OSError as exc:
                messages.append(f"{Path(file_path).name}：{exc}")
                continue
            if ReadingImportDialog(self, document=document).exec() != QDialog.DialogCode.Accepted:
                continue
            result = self.context.article_library.import_document(document)
            if not result.article:
                messages.append(result.message)
                continue
            imported.append(result.article)
            if result.status in {"imported", "restored"}:
                proofreading_ids.append(result.article.id)
        if imported:
            article = imported[-1]
            self.learning_content_page.show_list("all")
            self._reload_articles(preferred_article_id=article.id)
            mode = self.learning_content_page.catalog.entries[article.id].typing.mode
            self.learning_content_page.show_detail(article.id, mode)
        if messages:
            QMessageBox.information(self, "导入结果", "\n".join(messages))
        for article_id in proofreading_ids:
            self._start_article_proofreading(article_id, automatic=True)

    def _import_chinese_article(self) -> None:
        dialog = ChineseArticleDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        result = self.context.article_library.import_pasted_chinese(
            dialog.article_title(), dialog.article_text()
        )
        preferred_id = result.article.id if result.article else None
        if result.status == "error":
            QMessageBox.warning(self, "中文文章导入失败", result.message)
        else:
            self.learning_content_page.show_list("all")
            self._reload_articles(preferred_article_id=preferred_id)
            self.learning_content_page.show_detail(preferred_id, "chinese")

    def _proofread_selected_article(self) -> None:
        article_id = self._selected_article_id()
        if article_id is not None:
            self._start_article_proofreading(article_id, automatic=False)

    def _start_article_proofreading(self, article_id: int, *, automatic: bool) -> None:
        if article_id in self._proofreading_article_ids:
            if not automatic:
                QMessageBox.information(self, "文章检测", "这篇文章正在检测中，请稍候。")
            return
        article = self.context.article_library.get_article(article_id)
        if article is None:
            return
        try:
            provider = text_provider(self.context, self.settings, "proofread",
                                     DeepSeekArticleProofreadingProvider, timeout=30.0)
        except Exception as exc:
            message = str(exc) if isinstance(exc, (ArticleProofreadingError, TranslationProviderError)) else "无法读取校对服务密钥。"
            if not automatic or not self._proofreading_missing_key_notified:
                QMessageBox.information(self, "未执行文章检测", f"{message}\n文章已经正常保存，可在配置 Key 后点击“重新检测”。")
                self._proofreading_missing_key_notified = True
            return

        worker = ArticleProofreadingWorker(
            article_id,
            self.context.article_proofreading_service,
            provider,
            article.full_text,
        )
        self._proofreading_workers.add(worker)
        self._proofreading_article_ids.add(article_id)
        if self._selected_article_id() == article_id:
            self.proofread_button.setText("检测中…")
            self.proofread_button.setEnabled(False)
        worker.signals.completed.connect(
            lambda completed_id, result, current=worker: self._article_proofreading_completed(
                completed_id, result, current
            )
        )
        worker.signals.failed.connect(
            lambda failed_id, error, current=worker: self._article_proofreading_failed(
                failed_id, error, current
            )
        )
        self._thread_pool.start(worker)

    def _article_proofreading_completed(self, article_id: int, result, worker: ArticleProofreadingWorker) -> None:
        self._finish_article_proofreading(article_id, worker)
        article = self.context.article_library.get_article(article_id)
        if article is None:
            return
        if article.full_text != worker.text:
            QMessageBox.information(self, "检测结果已过期", "检测期间文章内容已经变化，请重新检测。")
            return
        if not result.issues and not result.differs_from(article.full_text):
            QMessageBox.information(self, "文章检测完成", f"《{article.title}》未发现明显的格式、拼写或单词错误。")
            return

        dialog = ArticleProofreadingDialog(article.title, article.full_text, result, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.context.article_library.replace_article_content(
                article_id,
                result.corrected_text,
                self.settings.section_target_characters,
            )
        except Exception as exc:
            QMessageBox.warning(self, "应用建议失败", str(exc))
            return
        self._reload_articles(preferred_article_id=article_id)
        QMessageBox.information(self, "文章已更新", "已应用建议并保留完整文章；本文进度已重置，历史练习记录仍然保留。")

    def _article_proofreading_failed(self, article_id: int, error: Exception, worker: ArticleProofreadingWorker) -> None:
        self._finish_article_proofreading(article_id, worker)
        if isinstance(error, ArticleProofreadingError) and error.category == "cancelled":
            return
        QMessageBox.warning(self, "文章检测失败", f"{error}\n文章内容没有发生更改，稍后可点击“重新检测”。")

    def _finish_article_proofreading(self, article_id: int, worker: ArticleProofreadingWorker) -> None:
        self._proofreading_workers.discard(worker)
        self._proofreading_article_ids.discard(article_id)
        if self._selected_article_id() == article_id:
            self.proofread_button.setText("重新检测")
            self.proofread_button.setEnabled(True)

    def _start_selected_article(self, mode: str) -> None:
        article_id = self._selected_article_id()
        if article_id is None:
            QMessageBox.information(self, "未选择文章", "请先选择一篇文章。")
            return
        self._persist_current_practice()
        material = self.context.practice_service.load_practice_material(
            article_id, mode=mode, sentence_mode=self.settings.sentence_learning_enabled,
        )
        self._begin_practice(material)

    def _begin_practice(
        self, material: PracticeMaterial, *, course_return: tuple[str, str] | None = None,
        retry_source: PracticeMaterial | None = None,
    ) -> None:
        if not self._flush_notebooks():
            return
        if material.article_id and material.practice_type in {"article", "article_section"}:
            page = self.learning_content_page
            if self.stack.currentWidget() is page:
                page.origin = page.content_stack.currentWidget()
            elif self.stack.currentWidget() is self.home_page:
                page.origin = page.catalog
        self.current_course_session = None
        self.current_course_return = course_return
        self._retry_source = retry_source
        self.current_material = material
        self.current_practice_saved = False
        self._sentence_attempt_ids = []
        use_sentence_mode = (
            self.settings.sentence_learning_enabled
            and material.speed_mode != "chinese"
            and material.practice_type in {"article", "article_section"}
            and material.section_id is not None
        )
        self.practice_view.notebook.hide()
        if material.practice_type == "course_paragraph" and course_return:
            course = self.context.course_repository.get_course(course_return[0])
            lesson = self.context.course_repository.get_lesson(*course_return)
            if course and lesson:
                self.practice_view.notebook.open_topic(self.context.database, Topic(
                    "course:" + course.stable_key, course.title, lesson.stable_key, lesson.title,
                ))
                self.practice_view.notebook.show()
        if use_sentence_mode:
            self.sentence_practice_view.notebook.open_topic(self.context.database, Topic(
                f"article:{material.article_id}", material.article_title, str(material.section_id),
                f"第 {material.section_index + 1} 段",
            ))
            sentences = self.context.sentence_service.ensure_for_section(material.section_id)
            self.sentence_practice_view.start_practice(material, sentences, self.settings)
            self.stack.setCurrentWidget(self.sentence_practice_view)
        else:
            hints: list[tuple[int, int, str]] = []
            speech_segments: list[tuple[int, int, str]] = []
            show_translation_panel = (
                material.speed_mode != "chinese"
                and material.practice_type in {"article", "article_section"}
                and material.section_id is not None
            )
            if show_translation_panel:
                sentences = self.context.sentence_service.ensure_for_section(material.section_id)
                leading_whitespace = len(material.section_text) - len(material.section_text.lstrip())
                section_start = sentences[0].start_offset - leading_whitespace if sentences else 0
                for sentence in sentences:
                    cached = self.context.translation_service.get(sentence.sentence_hash)
                    translation = cached.chinese_translation if cached and cached.status == "completed" else ""
                    hints.append((sentence.start_offset - section_start, sentence.end_offset - section_start, translation))
                    speech_segments.append((sentence.start_offset - section_start, sentence.end_offset - section_start, sentence.normalized_text))
            self.practice_view.set_translation_hints(hints, visible=show_translation_panel)
            self.practice_view.set_speech_segments(
                speech_segments,
                visible=show_translation_panel,
                speed=self.settings.tts_speed,
            )
            self.practice_view.start_practice(material, self.settings)
            self.stack.setCurrentWidget(self.practice_view)
        self.sidebar.hide()
        for button in self.nav_buttons.values():
            button.setProperty("active", "false")
            button.style().unpolish(button)
            button.style().polish(button)

    def _start_course_paragraph(self, course_id: str, lesson_id: str) -> None:
        paragraph = self.context.course_learning_service.get_typing_paragraph(course_id, lesson_id)
        lesson = self.context.course_repository.get_lesson(course_id, lesson_id)
        if not paragraph or lesson is None:
            self._show_courses()
            self.course_page.show_lesson(course_id, lesson_id)
            return
        self._persist_current_practice()
        self.audio_playback.stop()
        material = PracticeMaterial(
            article_id=None, article_title=lesson.title, section_id=None,
            section_index=0, section_count=1, section_text=paragraph,
            practice_type="course_paragraph",
        )
        self._begin_practice(material, course_return=(course_id, lesson_id))

    def _start_course_lesson(self, course_id: str, lesson_id: str, session_mode: str) -> None:
        if not self._flush_notebooks():
            return
        self._persist_current_practice()
        self._retry_source = None
        self.current_course_capability_item = None
        self.current_course_return = (course_id, lesson_id)
        try:
            if self.context.course_progress_service.get_enrollment(course_id) is None:
                self.context.course_progress_service.enroll(course_id)
            course_session = self.context.course_learning_service.build_session(
                course_id,
                lesson_id,
                session_mode="review" if session_mode == "writing" else session_mode,  # type: ignore[arg-type]
                include_all=session_mode == "writing",
            )
        except Exception as exc:
            try:
                course = self.context.course_repository.get_course(course_id)
            except Exception:
                course = None
            self._logger.error(
                "course learning session failed course_id=%s course_stable_key=%s lesson_id=%s reason=%s",
                course_id,
                course.stable_key if course else None,
                lesson_id,
                exc,
            )
            QMessageBox.warning(
                self,
                "无法开始课程",
                f"这个 Day 暂时无法开始：{exc}\n请返回课程页面重新加载后再试。",
            )
            self._show_courses()
            return

        self.current_course_session = course_session
        self.current_material = PracticeMaterial(
            article_id=None,
            article_title=f"{course_session.course_title} · {course_session.lesson_title}",
            section_id=None,
            section_index=0,
            section_count=1,
            section_text=course_session.section_text,
            practice_type="course_lesson",
        )
        self.current_practice_saved = False
        self._sentence_attempt_ids = []
        self.sentence_practice_view.notebook.open_topic(self.context.database, Topic(
            "course:" + course_session.course_stable_key, course_session.course_title,
            course_session.lesson_stable_key, course_session.lesson_title,
        ))
        review_indices = set()
        for index, key in enumerate(course_session.item_stable_keys):
            item = self.context.course_repository.get_sentence_by_stable_key(key)
            if item and not item.visual_prompt and (
                item.scene.startswith(("整段", "全文跟打", "连贯跟打"))
                or item.review_group.endswith(("-full-request", "-paragraph"))
            ):
                review_indices.add(index)
        self.sentence_practice_view.start_course_practice(
            self.current_material,
            list(course_session.typing_sentences),
            course_session.chinese_translations,
            course_session.core_words_by_item,
            course_session.core_patterns_by_item,
            course_session.visual_prompts,
            self.settings,
            review_indices=review_indices,
            source_keys=course_session.item_stable_keys,
            source_numbers=course_session.source_numbers,
        )
        if session_mode == "writing":
            self.sentence_practice_view._enter_writing(direct=True)
        self.stack.setCurrentWidget(self.sentence_practice_view)
        self.sidebar.hide()
        for button in self.nav_buttons.values():
            button.setProperty("active", "false")
            button.style().unpolish(button)
            button.style().polish(button)

    def _start_course_capability(
        self, course_id: str, lesson_id: str, capability: str
    ) -> None:
        try:
            items = self.context.course_capability_service.lesson_items(
                course_id,
                lesson_id,
                None,
            )
            if not items:
                raise ValueError("本 Day 没有可用的课程句子。")
            self.current_course_return = (course_id, lesson_id)
            if capability == "tts":
                item = items[0]
                self._request_course_speech(
                    item.text,
                    self.settings.tts_speed,
                    item.ref,
                    mark_listening=True,
                )
                return
            raise ValueError(f"不支持的课程能力：{capability}")
        except Exception as exc:
            self._logger.error(
                "course capability start failed course_id=%s lesson_id=%s capability=%s reason=%s",
                course_id,
                lesson_id,
                capability,
                exc,
            )
            QMessageBox.warning(self, "课程能力不可用", str(exc))

    def _current_course_capability_item(self) -> CourseCapabilityItem | None:
        session = self.current_course_session
        if session is None:
            return self.current_course_capability_item
        if self.sentence_practice_view.learning is not None:
            session.sync_index(self.sentence_practice_view.learning.current_index)
        stable_key = session.current_item_stable_key
        if stable_key is None:
            return None
        try:
            return self.context.course_capability_service.item(
                session.course_id, stable_key
            )
        except Exception as exc:
            self._handle_course_state_error("课程内容已刷新", stable_key, exc)
            return None

    def _active_practice_view(self):
        return self.sentence_practice_view if self.stack.currentWidget() is self.sentence_practice_view else self.practice_view

    def _pronounce_word(self, text):
        view = self.sentence_practice_view
        # A single word must never complete the course's whole-sentence listening task.
        self._request_speech_internal(text, view.speech_controls.speed,
                                      view.speech_controls, None)

    def _sentence_speed_selected(self, speed: float) -> None:
        if not self.sentence_practice_view.listening.mode:
            # Rate clicks always restart, even if the same file is playing or paused.
            self._stop_listening_audio()
        try:
            self.context.settings_service.remember_sentence_speed(speed)
        except sqlite3.Error:
            self._logger.warning("Unable to persist sentence speed")

    def _writing_audio(self, text, original):
        view = self.sentence_practice_view
        panel = view.writing
        if not panel.active or not text.strip():
            return
        view.listening.stop()
        ref = None
        if original and self.current_course_session:
            item = self.context.course_capability_service.item(self.current_course_session.course_id, panel.key)
            ref = item.ref if item else None
        self._request_speech_internal(text, view.speech_controls.speed, panel, ref)

    def _writing_collect(self, hint):
        panel = self.sentence_practice_view.writing
        if not panel.active or not self.current_course_session:
            return
        try:
            item = self.context.course_capability_service.item(self.current_course_session.course_id, panel.key)
            result = self.context.vocabulary_learning_service.collect(
                hint.word, sentence=item.text, content_ref=item.ref, start_offset=hint.offset,
                end_offset=hint.offset+len(hint.source), typing_target_count=self.settings.vocabulary_typing_count)
            self._store_review_gloss(result, hint.chinese)
            self._reactivate(result)
            self._refresh_vocabulary_page()
            panel.save_hint.setText("已加入")
        except (ValueError, LookupError, sqlite3.Error, RuntimeError):
            panel.notice("这个词暂时无法加入，请稍后重试。")

    def _stop_listening_audio(self):
        view = self.sentence_practice_view
        if self._active_speech_control not in (view.speech_controls, view.listening, view.writing) and self.stack.currentWidget() is not view:
            return
        self._active_speech_control = None
        self._active_speech_ref = self._active_course_activity_ref = None
        self._active_speech_text = ""
        self.audio_playback.stop()
        # Release any open WAV before replacing/deleting it on Windows.
        self.audio_playback.player.setSource(QUrl())
        view.speech_controls.set_state("ready")

    def _play_local_take(self, path):
        self._active_speech_control = self.sentence_practice_view.listening
        self._active_course_activity_ref = self._active_speech_ref = None
        self._active_speech_text = ""
        self.audio_playback.toggle(path)

    def _listening_reference(self, index, speed, play):
        view = self.sentence_practice_view
        panel = view.listening
        if index < 0 or index >= len(view.sentences):
            return
        text = view.sentences[index].normalized_text
        item = None
        if self.current_course_session and panel.key:
            try:
                item = self.context.course_capability_service.item(self.current_course_session.course_id, panel.key)
            except (ValueError, LookupError, RuntimeError, sqlite3.Error):
                pass
        ref = item.ref if item else None
        if play:
            view._suspend_input()
            self._request_speech_internal(text, speed, panel, ref,
                                          mark_listening=bool(item and "listening" in item.activity_types))
            return
        request = speech_request(self.settings, text, speed)
        try:
            service = self.context.tts_service
            cached = service.get_cached_course(ref, request) if ref else service.get_cached(request)
            if cached:
                panel.decoder.load(cached.file_path)
            else:
                panel.tracks["standard"].details.setText("点击播放准备示范")
        except (OSError, ValueError, sqlite3.Error):
            panel.tracks["standard"].details.setText("点击重试")

    def _request_speech(self, text: str, speed: float, controls=None) -> None:
        content_ref = None
        mark_listening = False
        if (
            self.current_course_session is not None
            and self.stack.currentWidget() is self.sentence_practice_view
        ):
            item = self._current_course_capability_item()
            content_ref = item.ref if item is not None else None
            mark_listening = bool(
                item is not None and "listening" in item.activity_types
            )
        self._request_speech_internal(
            text,
            speed,
            controls,
            content_ref,
            mark_listening=mark_listening,
        )

    def _request_course_speech(
        self,
        text: str,
        speed: float,
        content_ref: LearningContentRef,
        controls=None,
        *,
        mark_listening: bool = False,
    ) -> None:
        self._request_speech_internal(
            text,
            speed,
            controls,
            content_ref,
            mark_listening=mark_listening,
        )

    def _request_speech_internal(
        self,
        text: str,
        speed: float,
        controls,
        content_ref: LearningContentRef | None,
        *,
        mark_listening: bool = False,
    ) -> None:
        request = speech_request(self.settings, text, speed)
        self._active_tts_worker = None
        self._active_speech_control = controls
        self._active_speech_text = text
        self._active_speech_ref = content_ref
        self._active_course_activity_ref = content_ref if mark_listening else None
        if self._active_course_activity_ref is not None:
            try:
                self.context.course_capability_service.start_listening(
                    self._active_course_activity_ref
                )
            except Exception as exc:
                self._logger.error(
                    "course listening start failed item_stable_key=%s reason=%s",
                    self._active_course_activity_ref.item_stable_key,
                    exc,
                )
                self._active_course_activity_ref = None
        try:
            cached = (
                self.context.tts_service.get_cached_course(content_ref, request)
                if content_ref is not None
                else self.context.tts_service.get_cached(request)
            )
        except Exception as exc:
            self._logger.error(
                "tts cache read failed item_stable_key=%s reason=%s",
                content_ref.item_stable_key if content_ref is not None else None,
                exc,
            )
            message = "音频缓存暂时无法读取，请稍后重试。"
            if controls:
                controls.set_state("error", message)
            else:
                QMessageBox.warning(self, "语音不可用", message)
            return
        if cached:
            self.context.tts_service.mark_played(cached.cache_key)
            self.audio_playback.toggle(cached.file_path)
            return
        try:
            provider = speech_provider(self.context, request, MiniMaxTTSProvider)
        except Exception as exc:
            message = (
                str(exc)
                if isinstance(exc, TTSProviderError)
                else "无法读取朗读服务凭据，请在设置中重新配置。"
            )
            if controls:
                controls.set_state("error", message)
            else:
                QMessageBox.information(self, "语音不可用", message)
            return
        if controls:
            controls.set_state("loading", "正在准备语音")
        worker = TTSWorker(
            self.context.tts_service, provider, request, content_ref=content_ref
        )
        self._tts_workers.add(worker)
        self._active_tts_worker = worker
        worker.listening_generation = self.sentence_practice_view.listening.generation
        worker.signals.completed.connect(lambda item, audio, w=worker, ref=content_ref: self._speech_generated(item, audio, w, ref))
        worker.signals.failed.connect(lambda item, error, w=worker, ref=content_ref: self._speech_generation_failed(item, error, w, ref))
        self._thread_pool.start(worker)

    def _speech_generated(self, request, audio, worker, content_ref=None) -> None:
        self._tts_workers.discard(worker)
        if worker is not self._active_tts_worker:
            return
        self._active_tts_worker = None
        if getattr(worker, "listening_generation", None) not in (None, self.sentence_practice_view.listening.generation):
            return
        if request.text != self._active_speech_text or content_ref != self._active_speech_ref:
            return
        self.context.tts_service.mark_played(audio.cache_key)
        self.audio_playback.toggle(audio.file_path)
        if self.audio_playback.is_playing() and self._active_speech_control:
            self._active_speech_control.set_state("playing")

    def _speech_generation_failed(self, request, error, worker, content_ref=None) -> None:
        self._tts_workers.discard(worker)
        if worker is not self._active_tts_worker:
            return
        self._active_tts_worker = None
        if getattr(worker, "listening_generation", None) not in (None, self.sentence_practice_view.listening.generation):
            return
        if request.text == self._active_speech_text and content_ref == self._active_speech_ref:
            if self._active_speech_control:
                self._active_speech_control.set_state("error", str(error))
            else:
                QMessageBox.warning(self, "语音生成失败", str(error))
        if content_ref is not None and content_ref == self._active_course_activity_ref:
            self._active_course_activity_ref = None
            try:
                self.context.course_capability_service.fail_listening(content_ref)
            except Exception as exc:
                self._logger.error("course listening failure save failed reason=%s", exc)

    def _speech_sentence_changed(self, text: str) -> None:
        if text != self._active_speech_text:
            self.audio_playback.stop()
            if self._active_speech_control:
                self._active_speech_control.set_state("ready")
            self._active_speech_text = text

    def _prepare_sentence_content(self, sentence: ArticleSentence, speed: float) -> None:
        if (
            self.current_course_session is None
            and self.settings.show_translation_after_sentence
            and self.settings.translation_auto_on_demand
        ):
            self._request_sentence_translation(sentence, prefetch=True)
        item = self._current_course_capability_item() if self.current_course_session else None
        self._prefetch_sentence_speech(
            sentence.normalized_text,
            speed,
            item.ref if item is not None else None,
        )

    def _prefetch_sentence_speech(
        self,
        text: str,
        speed: float,
        content_ref: LearningContentRef | None = None,
    ) -> None:
        request = speech_request(self.settings, text, speed)
        try:
            cached = (
                self.context.tts_service.get_cached_course(content_ref, request)
                if content_ref is not None
                else self.context.tts_service.get_cached(request)
            )
            if cached:
                return
            provider = speech_provider(self.context, request, MiniMaxTTSProvider)
        except Exception as exc:
            self._logger.info(
                "sentence speech prefetch skipped reason=%s", type(exc).__name__
            )
            return
        worker = TTSWorker(
            self.context.tts_service,
            provider,
            request,
            content_ref=content_ref,
        )
        self._tts_workers.add(worker)
        worker.signals.completed.connect(
            lambda _request, _audio, w=worker: self._speech_prefetch_finished(w)
        )
        worker.signals.failed.connect(
            lambda _request, error, w=worker: self._speech_prefetch_failed(error, w)
        )
        self._thread_pool.start(worker)

    def _speech_prefetch_finished(self, worker: TTSWorker) -> None:
        self._tts_workers.discard(worker)

    def _speech_prefetch_failed(self, error: Exception, worker: TTSWorker) -> None:
        self._tts_workers.discard(worker)
        self._logger.info(
            "sentence speech prefetch failed reason=%s", type(error).__name__
        )

    def _speech_playback_state_changed(self, state: str) -> None:
        if self._active_speech_control:
            self._active_speech_control.set_state(state)
        if state == "playing" and self._active_course_activity_ref is not None:
            content_ref = self._active_course_activity_ref
            self._active_course_activity_ref = None
            try:
                self.context.course_capability_service.complete_listening(content_ref)
                if self.current_course_return:
                    self.course_page.show_lesson(*self.current_course_return)
            except Exception as exc:
                self._logger.error("course listening completion failed reason=%s", exc)
        if state in {"stopped","finished"} and self.stack.currentWidget() in {self.practice_view,self.sentence_practice_view,self.word_learning_page}:
            self._track_learning_activity("audio_finished")

    def _speech_playback_failed(self, message: str) -> None:
        if self._active_speech_control:
            self._active_speech_control.set_state("error", message or "音频播放失败。")
        else:
            QMessageBox.warning(
                self,
                "音频播放失败",
                message or "音频播放失败，请检查播放设备。",
            )

    def _active_snapshot(self):
        view = self._active_practice_view()
        return view.current_snapshot() if view is self.sentence_practice_view else view.session.snapshot()

    def _save_sentence_attempt(self, attempt) -> None:
        if self.current_course_session is not None:
            if self.sentence_practice_view.learning is not None:
                self.current_course_session.sync_index(self.sentence_practice_view.learning.current_index)
            item_stable_key = self.current_course_session.current_item_stable_key
            if item_stable_key:
                try:
                    progress = self.context.course_progress_service
                    run = self.current_course_session.run
                    typing = self.sentence_practice_view.learning.current_session.snapshot()

                    def record_pass(db, now):
                        if run:
                            progress.history.record(db, run, item_stable_key, attempt, typing, now)

                    progress.complete_item(self.current_course_session.course_id, item_stable_key,
                                           record_pass=record_pass)
                    current_index = self.current_course_session.current_index
                    activity_types = self.current_course_session.activity_types_by_item[
                        current_index
                    ]
                    if "reinforcement" in activity_types:
                        self.context.course_progress_service.complete_activity(
                            self.current_course_session.course_id,
                            item_stable_key,
                            "review",
                        )
                except Exception as exc:
                    self._handle_course_state_error("保存课程进度失败", item_stable_key, exc)
            return
        with self.context.database.transaction() as connection:
            attempt_id = self._sentence_attempts.insert(connection, attempt)
        self._sentence_attempt_ids.append(attempt_id)

    def _handle_course_state_error(
        self,
        action: str,
        item_stable_key: str | None,
        exc: Exception,
    ) -> None:
        session = self.current_course_session
        self._logger.error(
            "course learning state error action=%s course_id=%s course_stable_key=%s lesson_stable_key=%s item_stable_key=%s reason=%s",
            action,
            session.course_id if session else None,
            session.course_stable_key if session else None,
            session.lesson_stable_key if session else None,
            item_stable_key,
            exc,
        )
        self.sentence_practice_view.state_label.setText(
            f"{action}。课程内容可能已刷新；当前输入仍可继续，退出后请重新加载课程。"
        )

    def _attach_sentence_attempts(self) -> None:
        session = self._active_practice_view().session
        if not self._sentence_attempt_ids or session is None or session.persisted_session_id is None:
            return
        with self.context.database.transaction() as connection:
            self._sentence_attempts.attach_to_session(connection, self._sentence_attempt_ids, session.persisted_session_id)

    def _request_sentence_translation(self, sentence, retry: bool = False, *, prefetch: bool = False) -> None:
        service, model = self.settings.route("daily")
        decision = self.context.translation_service.prepare(
            sentence, provider=service, model=model,
            prompt_version=self.settings.translation_prompt_version,
            retry=retry,
        )
        if decision.cached and decision.cached.status == "completed":
            if not prefetch and self._can_reveal_sentence_translation(sentence):
                self.sentence_practice_view.show_translation(decision.cached, cached=True)
            return
        if not decision.should_request:
            if (
                not prefetch
                and decision.cached
                and decision.cached.status == "failed"
                and self._can_reveal_sentence_translation(sentence)
            ):
                self.sentence_practice_view.show_translation_failed(decision.cached.error_message or "翻译失败")
            return
        if not prefetch:
            self._handle_learning_update(self.context.learning_time_tracker.suspend_for_network())
        try:
            provider = text_provider(self.context, self.settings, "daily", DeepSeekTranslationProvider, timeout=10.0)
        except Exception as exc:
            error = exc if isinstance(exc, TranslationProviderError) else TranslationProviderError("credential", "无法读取 API Key。")
            self.context.translation_service.fail(sentence.sentence_hash, error)
            if not prefetch and self._can_reveal_sentence_translation(sentence):
                self.sentence_practice_view.show_translation_failed(str(error))
            return
        index = self.sentence_practice_view.sentences.index(sentence)
        previous = self.sentence_practice_view.sentences[index - 1].normalized_text if index > 0 else ""
        following = self.sentence_practice_view.sentences[index + 1].normalized_text if index + 1 < len(self.sentence_practice_view.sentences) else ""
        worker = TranslationWorker(self.context.translation_service, provider, sentence, previous=previous, following=following)
        self._translation_workers.add(worker)
        worker.signals.completed.connect(lambda item, result, p=provider, w=worker: self._translation_completed(item, result, p, w))
        worker.signals.failed.connect(lambda item, error, w=worker: self._translation_failed(item, error, w))
        self._thread_pool.start(worker)

    def _translation_completed(self, sentence, result, provider, worker) -> None:
        self._translation_workers.discard(worker)
        cached = self.context.translation_service.complete(
            sentence.sentence_hash, result, provider=provider.name, model=provider.model,
            prompt_version=self.settings.translation_prompt_version,
        )
        self.reading_controller.refresh_cache(sentence.sentence_hash)
        if cached and self._can_reveal_sentence_translation(sentence):
            self.sentence_practice_view.show_translation(cached)

    def _translation_failed(self, sentence, error, worker) -> None:
        self._translation_workers.discard(worker)
        provider_error = error if isinstance(error, TranslationProviderError) else TranslationProviderError("unknown", "翻译请求失败。")
        self.context.translation_service.fail(sentence.sentence_hash, provider_error)
        self.reading_controller.refresh_cache(sentence.sentence_hash)
        if self._can_reveal_sentence_translation(sentence):
            self.sentence_practice_view.show_translation_failed(str(provider_error))

    def _can_reveal_sentence_translation(self, sentence: ArticleSentence) -> bool:
        current = self.sentence_practice_view.current_sentence
        learning = self.sentence_practice_view.learning
        return bool(
            self.stack.currentWidget() is self.sentence_practice_view
            and self.current_course_session is None
            and current
            and current.sentence_hash == sentence.sentence_hash
            and learning
            and learning.state == SentenceLearningState.LEARNING_PAUSED
        )

    def _edit_sentence_translation(self, sentence) -> None:
        cached = self.context.translation_service.get(sentence.sentence_hash)
        current = cached.chinese_translation if cached else ""
        text, accepted = QInputDialog.getMultiLineText(self, "编辑翻译", "中文翻译：", current)
        if accepted and text.strip():
            updated = self.context.translation_service.edit(sentence.sentence_hash, text.strip(), cached.key_expressions if cached else [])
            if updated:
                self.sentence_practice_view.show_translation(updated)
    def _rename_selected_article(self) -> None:
        article_id = self._selected_article_id()
        if article_id is None:
            return
        article = self.context.article_library.get_article(article_id)
        if article is None:
            return
        text, accepted = QInputDialog.getText(self, "重命名文章", "新的标题：", text=article.title)
        if accepted and text.strip():
            self.context.article_library.rename_article(article_id, text.strip())
            self._reload_articles()

    def _delete_selected_article(self) -> None:
        article_id = self._selected_article_id()
        if article_id is None:
            return
        answer = QMessageBox.question(self, "删除文章", "删除后文章会从列表中隐藏，但历史记录会保留。")
        if answer == QMessageBox.StandardButton.Yes:
            self.context.article_library.soft_delete_article(article_id)
            self._reload_articles()
            self._refresh_history()
            self._refresh_statistics()

    def _resegment_selected_article(self) -> None:
        article_id = self._selected_article_id()
        if article_id is None:
            return
        answer = QMessageBox.question(self, "重新分段", "重新分段会重置当前文章进度，但不会删除历史记录。")
        if answer == QMessageBox.StandardButton.Yes:
            self.context.article_library.resegment_article(article_id, self.settings.section_target_characters)
            self._reload_articles()

    def _save_settings(self) -> None:
        if self.settings_page.pending_key():
            QMessageBox.information(self.settings_dialog, "密钥尚未保存", "请在「AI 服务」单独保存密钥或清空输入框。")
            return
        try:
            self.settings = self.context.settings_service.save_settings(self.settings_page.build_settings())
        except Exception:
            QMessageBox.warning(self.settings_dialog, "保存失败", "无法写入本机设置，请检查数据目录后重试。")
            return
        self.context.fsrs_review_service.set_desired_retention(self.settings.fsrs_desired_retention)
        self._apply_settings()
        self._refresh_statistics()
        if self.stack.currentWidget() in (self.home_page, self.special_practice_page):
            self._refresh_home_tasks()
        elif self.stack.currentWidget() is self.vocabulary_page:
            self._refresh_review_banner()
        if self.settings_dialog.isVisible():
            self.settings_dialog.accept()

    def _confirm_delete_key(self, service, delete):
        if QMessageBox.question(
            self.settings_dialog, "删除密钥", f"确定立即删除已保存的 {service} 密钥吗？取消设置无法撤销此操作。",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel,
        ) == QMessageBox.Yes:
            delete()

    def _change_key(self, service, store, field, display, mask, *, delete=False):
        key = field.text().strip()
        if service == "OpenAI" and key and not delete and (not key.isascii() or not key.isprintable() or " " in key):
            QMessageBox.information(self.settings_dialog, "密钥格式有误", "请粘贴完整的项目密钥，去掉空格和换行。")
            return
        if not key and not delete:
            QMessageBox.information(self.settings_dialog, "未输入密钥", f"请输入 {service} API 密钥。")
            return
        try:
            if delete:
                store.delete()
            else:
                store.set(key)
        except Exception:
            QMessageBox.critical(self.settings_dialog, "操作失败", f"无法更新{credential_storage_label()}中的密钥。")
            return
        field.clear()
        display(mask(None if delete else key))
        if not delete:
            QMessageBox.information(self.settings_dialog, "保存成功", f"{service} 密钥已保存到{credential_storage_label()}。")

    def _save_openai_key(self, *, delete=False):
        page = self.settings_page
        self._change_key("OpenAI", self.context.openai_credential_store, page.openai_input,
                         page.openai_status.setText, mask_secret, delete=delete)

    def _test_openai(self):
        settings = self.settings_page.build_settings()
        if QMessageBox.question(
            self.settings_dialog, "测试 OpenAI",
            "将分别测试所选文字模型、Realtime 朗读和口语评测模型。仅发送测试文字和合成音频，"
            "不使用麦克风。可能产生费用，赠送额度用完后可能扣除购买余额。继续吗？",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel,
        ) == QMessageBox.Yes:
            self._run_settings_task(self.settings_page.test_openai_button,
                                    lambda: probe_openai(self.context, settings), "OpenAI")

    def _save_api_key(self, *, delete=False):
        page = self.settings_page
        self._change_key("DeepSeek", self.context.credential_store, page.api_key_input,
                         page.set_api_key_status, mask_api_key, delete=delete)

    def _delete_api_key(self):
        self._save_api_key(delete=True)

    def _save_tts_key(self, *, delete=False):
        page = self.settings_page
        self._change_key("MiniMax", self.context.tts_credential_store, page.tts_api_key_input,
                         page.set_tts_api_key_status, mask_secret, delete=delete)

    def _delete_tts_key(self):
        self._save_tts_key(delete=True)

    def _test_api_connection(self):
        model = self.settings_page.build_settings().translation_model

        def test():
            provider = DeepSeekTranslationProvider(self.context.credential_store.get() or "", model=model, timeout=10.0)
            provider.test_connection()

        self._run_settings_task(self.settings_page.test_api_button, test, "DeepSeek")

    def _voice_request(self, text):
        settings = self.settings_page.build_settings()
        return speech_request(settings, text, settings.tts_speed)

    def _test_tts_connection(self):
        settings = self.settings_page.build_settings()
        request = speech_request(replace(settings, tts_provider="minimax"), "Hello.", settings.tts_speed)

        def test():
            provider = MiniMaxTTSProvider(self.context.tts_credential_store.get() or "", timeout=10.0)
            provider.synthesize(request)  # A cache hit is not a connection test.

        self._run_settings_task(self.settings_page.test_tts_button, test, "MiniMax")

    def _preview_voice(self):
        request = self._voice_request("A little practice every day makes a difference.")
        service = self.context.tts_service

        def preview():
            cached = service.get_cached(request)
            if cached:
                return cached
            provider = speech_provider(self.context, request, MiniMaxTTSProvider, timeout=10)
            return service.get_or_generate(provider, request)

        self._run_settings_task(self.settings_page.preview_voice_button, preview, "试听")

    def _run_settings_task(self, button, operation, name):
        if button in self._settings_tasks:
            return
        pause = self._settings_pause
        task = VocabularyTask(operation)
        self._settings_tasks[button] = task
        button.setEnabled(False)

        def finish(result, success):
            self._settings_tasks.pop(button, None)
            button.setEnabled(True)
            if self._settings_pause is not pause or pause is None:
                return
            if not success:
                QMessageBox.warning(self.settings_dialog, "请求失败", f"{name}失败，请检查已保存的密钥、模型和网络。")
            elif name == "OpenAI":
                QMessageBox.information(self.settings_dialog, "OpenAI 测试结果", result)
            elif name == "试听":
                if self._preview_audio is None:
                    self._preview_audio = AudioPlaybackService(self.settings_dialog)
                    self._preview_audio.playback_failed.connect(self._preview_failed)
                self._preview_audio.toggle(result.file_path)
                self._refresh_voice_cache()
            else:
                QMessageBox.information(self.settings_dialog, "测试连接", f"{name} 连接成功。")

        task.signals.completed.connect(lambda result: finish(result, True))
        task.signals.failed.connect(lambda _: finish(None, False))
        self._thread_pool.start(task)

    def _preview_failed(self, _error):
        if self.settings_dialog.isVisible():
            QMessageBox.warning(self.settings_dialog, "试听失败", "请检查声音输出设备和语音文件。")

    def _clear_tts_cache(self) -> None:
        if self._tts_workers or self.settings_page.preview_voice_button in self._settings_tasks:
            QMessageBox.information(self.settings_dialog, "语音生成中", "请等待当前语音生成完成后再清理缓存。")
            return
        if QMessageBox.question(
            self.settings_dialog, "清理语音缓存", "确定删除全部本地语音缓存吗？文章、翻译和练习记录不会受影响。",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel,
        ) != QMessageBox.Yes:
            return
        if self._preview_audio is not None:
            self._preview_audio.stop()
        self.audio_playback.stop()
        try:
            self.context.tts_service.clear_cache()
        except OSError:
            QMessageBox.warning(self.settings_dialog, "清理失败", "部分缓存文件仍在使用，请稍后重试。")
        self._refresh_voice_cache()

    def _translate_selected_article(self) -> None:
        article_id = self._selected_article_id()
        if article_id is None:
            return
        self._translate_article(article_id)

    def _translate_current_article(self) -> None:
        if self.current_material is None or self.current_material.article_id is None:
            return
        self._translate_article(self.current_material.article_id)

    def _translate_article(self, article_id: int) -> None:
        if self._bulk_running or self._bulk_worker is not None:
            QMessageBox.information(self, "整篇翻译", "上一次翻译尚未结束，请稍后再试。")
            return
        sentences = [
            item for section in self.context.article_library.get_sections(article_id)
            for item in self.context.sentence_service.ensure_for_section(section.id)
        ]
        pending = self.context.translation_service.plan_article(sentences)
        if not pending:
            QMessageBox.information(self, "整篇翻译", "没有需要发送的新句子，已有译文或正在翻译的句子会自动复用。")
            return
        try:
            provider = text_provider(self.context, self.settings, "bulk", DeepSeekTranslationProvider, timeout=10.0)
        except Exception as exc:
            QMessageBox.warning(self, "无法开始翻译", str(exc))
            return
        estimated = sum(len(item.normalized_text) for item in pending)
        answer = QMessageBox.question(
            self, "翻译整篇文章",
            f"本文共 {len(sentences)} 句，去重并排除已有译文和进行中的请求后，需翻译 {len(pending)} 句。"
            f"\n预计发送约 {estimated} 个正文字符，未计入失败重试。\n\n是否继续？",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if hasattr(self, "_bulk_progress"):
            self._bulk_progress.deleteLater()
        self._bulk_provider = provider
        self._bulk_queue = deque(pending)
        self._bulk_total = len(pending)
        self._bulk_done = self._bulk_success = self._bulk_failed = 0
        self._bulk_retry_counts = {}
        self._bulk_running = True
        progress = QProgressDialog("正在翻译文章……", "取消", 0, self._bulk_total, self)
        self._bulk_progress = progress
        progress.setWindowTitle("翻译整篇文章")
        progress.setAutoReset(False)
        progress.canceled.connect(lambda: self._cancel_bulk_translation(progress))
        progress.show()
        self._start_next_bulk_translation(progress)

    def _start_next_bulk_translation(self, progress: QProgressDialog) -> None:
        if not self._bulk_running or progress is not self._bulk_progress:
            return
        while self._bulk_queue:
            sentence = self._bulk_queue.popleft()
            decision = self.context.translation_service.prepare_article_sentence(
                sentence, provider=self._bulk_provider.name, model=self._bulk_provider.model,
                prompt_version=self.settings.translation_prompt_version,
            )
            if not decision.should_request:
                self._bulk_done += 1
                self._bulk_success += int(bool(decision.cached and decision.cached.status == "completed"))
                progress.setValue(self._bulk_done)
                continue
            worker = TranslationWorker(self.context.translation_service, self._bulk_provider, sentence)
            self._bulk_worker = worker
            self._translation_workers.add(worker)
            worker.signals.completed.connect(lambda item, result: self._bulk_translation_completed(item, result, worker))
            worker.signals.failed.connect(lambda item, error: self._bulk_translation_failed(item, error, worker))
            self._thread_pool.start(worker)
            return
        self._bulk_running = False
        skipped = self._bulk_total - self._bulk_success - self._bulk_failed
        progress.setLabelText(f"翻译结束，成功 {self._bulk_success} 句，失败 {self._bulk_failed} 句，跳过 {skipped} 句。")
        progress.setCancelButtonText("关闭")

    def _bulk_translation_completed(self, sentence, result, worker) -> None:
        self._translation_completed(sentence, result, worker.provider, worker)
        self._bulk_worker = None
        self._finish_bulk_sentence(success=True)

    def _bulk_translation_failed(self, sentence, error, worker) -> None:
        self._translation_failed(sentence, error, worker)
        self._bulk_worker = None
        if not self._bulk_running:
            return
        retryable = getattr(error, "category", None) in {"rate_limit", "server", "timeout", "network"}
        retry_count = self._bulk_retry_counts.get(sentence.sentence_hash, 0)
        if self._bulk_provider.name == "openai" and getattr(error, "category", None) in {
            "quota", "invalid_key", "permission", "rate_limit", "model", "request"
        }:
            self._bulk_running = False
            self._bulk_queue.clear()
            self._bulk_progress.setLabelText(f"已停止整篇翻译，完成 {self._bulk_success} 句。{error}")
            self._bulk_progress.setCancelButtonText("关闭")
            return
        if self._bulk_provider.name != "openai" and retryable and retry_count < 2:
            self._bulk_retry_counts[sentence.sentence_hash] = retry_count + 1
            self._bulk_queue.appendleft(sentence)
            delay_ms = 1000 * (2 ** retry_count)
            progress = self._bulk_progress
            progress.setLabelText(f"请求暂时失败，{delay_ms // 1000} 秒后重试……")
            QTimer.singleShot(delay_ms, lambda: self._start_next_bulk_translation(progress))
            return
        self._finish_bulk_sentence(success=False)

    def _finish_bulk_sentence(self, *, success: bool) -> None:
        if not self._bulk_running:
            return
        self._bulk_done += 1
        self._bulk_success += int(success)
        self._bulk_failed += int(not success)
        self._bulk_progress.setValue(self._bulk_done)
        self._bulk_progress.setLabelText(
            f"{self._bulk_done} / {self._bulk_total} · 成功 {self._bulk_success} · 失败 {self._bulk_failed}"
        )
        self._start_next_bulk_translation(self._bulk_progress)

    def _cancel_bulk_translation(self, progress: QProgressDialog) -> None:
        if progress is self._bulk_progress:
            self._bulk_running = False
            self._bulk_queue.clear()

    def _open_data_dir(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.context.paths.data_dir)))

    def _flush_notebooks(self) -> bool:
        for view in (self.sentence_practice_view, self.practice_view):
            if not view.notebook.flush():
                QMessageBox.warning(self, "草稿尚未保存", "请检查磁盘空间或先复制草稿内容，再重试。")
                return False
        return True

    def _backup_database(self) -> None:
        if not self._flush_notebooks():
            return
        try:
            backup = self.context.data_management_service.backup_database()
            QMessageBox.information(self.settings_dialog, "备份完成", f"数据库备份已保存：\n{backup}")
        except Exception as exc:
            QMessageBox.critical(self.settings_dialog, "备份失败", f"无法创建数据库备份：\n{exc}")

    def _restore_database(self) -> None:
        if self.stack.currentWidget() in (self.practice_view, self.sentence_practice_view,
                                          self.word_learning_page, self.fsrs_review_page):
            QMessageBox.information(self.settings_dialog, "正在练习", "请先结束当前练习，再恢复数据库。")
            return
        if self.settings_page.dirty():
            QMessageBox.information(self.settings_dialog, "尚未保存", "请先保存或取消设置，再恢复数据库。")
            return
        if not self._flush_notebooks():
            return
        path, _ = QFileDialog.getOpenFileName(self.settings_dialog, "选择数据库备份", str(self.context.paths.backups_dir), "SQLite 数据库 (*.db);;所有文件 (*.*)")
        if not path:
            return
        answer = QMessageBox.warning(
            self.settings_dialog,
            "恢复数据库",
            f"恢复会替换当前数据库。程序会先创建当前数据的安全备份；{credential_storage_label()}中的 API Key 不受影响。是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if (self._thread_pool.activeThreadCount() or self._settings_tasks or self._translation_workers or self._vocabulary_workers or self._review_gloss_tasks
                or self._proofreading_workers or self._tts_workers or self.reading_controller.workers
                or getattr(getattr(self, "dictionary_card", None), "_workers", None)
                or self._bulk_running):
            QMessageBox.information(self.settings_dialog, "后台任务进行中", "请等翻译、朗读或单词查询结束后再恢复数据库。")
            return
        try:
            safety_backup = self.context.data_management_service.restore_database(Path(path))
        except Exception as exc:
            QMessageBox.critical(self.settings_dialog, "恢复失败", f"数据库未能恢复：\n{exc}")
            return
        try:
            self.audio_playback.stop()
            self.current_material = None
            self.preview_special_material = None
            self.special_practice_page.set_preview("", "")
            self.reading_page.material = None
            self.learning_content_page.show_list("all")
            self._enrichment_errors.clear()
            self._review_gloss_tasks.clear()
            self._dashboard_day = None
            if self._settings_pause:
                self._settings_pause.invalidated = True
            self.settings = self.context.settings_service.get_settings()
            self.context.fsrs_review_service.set_desired_retention(self.settings.fsrs_desired_retention)
            self._apply_settings()
            self._reload_articles()
            self._refresh_history()
            self._refresh_statistics()
            self._refresh_vocabulary_page()
            self._refresh_special_practice_page()
            if self.stack.currentWidget() is self.home_page:
                self._refresh_home_content()
            elif self.stack.currentWidget() is self.study_overview:
                self._refresh_study_overview()
            elif self.stack.currentWidget() is self.course_page:
                self.course_page.reload(resume=True)
            self._refresh_daily_learning()
            QMessageBox.information(self.settings_dialog, "恢复完成", f"数据库已恢复。恢复前的安全备份：\n{safety_backup}")
        except Exception as exc:
            QMessageBox.warning(self.settings_dialog, "数据库已恢复", f"请重新启动以刷新界面。恢复前的安全备份：\n{safety_backup}\n{exc}")

    def _export_diagnostics(self) -> None:
        directory = QFileDialog.getExistingDirectory(self.settings_dialog, "选择诊断日志保存位置", str(self.context.paths.data_dir))
        if not directory:
            return
        try:
            archive = self.context.data_management_service.export_diagnostics(Path(directory))
            QMessageBox.information(self.settings_dialog, "导出完成", f"诊断日志已导出：\n{archive}")
        except Exception as exc:
            QMessageBox.critical(self.settings_dialog, "导出失败", f"无法导出诊断日志：\n{exc}")

    def _show_about(self) -> None:
        QMessageBox.information(
            self.settings_dialog,
            f"关于{APP_NAME}",
            f"{APP_NAME}\n{APP_TAGLINE}\n版本 {__version__}\n\n"
            "本程序默认把学习数据保存在本机。在线翻译和 AI 语音仅在你主动配置对应服务后使用。\n\n"
            "版本信息与隐私说明请查看项目 README、PRIVACY.md 和 THIRD_PARTY_NOTICES.md。",
        )

    def _leave_practice_view(self) -> None:
        self.audio_playback.stop()
        if not self._confirm_leave_practice():
            return
        source = self._retry_source or self.current_material
        self._retry_source = None
        if self.current_course_return is not None:
            course_id, lesson_id = self.current_course_return
            self.current_course_session = None
            self.current_course_return = None
            self.current_material = None
            self._show_courses()
            self.course_page.show_lesson(course_id, lesson_id)
            return
        if source and source.practice_type == "saved_sentence":
            self._show_vocabulary()
        elif source and source.article_id and source.practice_type in {"article", "article_section"}:
            self._return_to_articles()
        elif source and source.speed_mode == "chinese":
            self._show_chinese_typing()
        elif source and source.practice_type not in {"article", "article_section"}:
            self._show_special_practice()
        else:
            self._show_library()

    def _persist_current_practice(self) -> None:
        if self.current_practice_saved:
            return
        if self._retry_source or (self.current_material and self.current_material.practice_type == "course_paragraph"):
            # Optional drills never write the source text or advance the study plan.
            self.current_practice_saved = True
            return
        if self.current_course_session is not None:
            if self.sentence_practice_view.learning is not None:
                self.current_course_session.sync_index(self.sentence_practice_view.learning.current_index)
            self.current_practice_saved = True
            return
        if self.current_material is None or self._active_practice_view().session is None:
            self.current_practice_saved = True
            return
        snapshot = self._active_snapshot()
        self.context.practice_service.save_interrupted_session(
            self.current_material,
            self._active_practice_view().session,
            snapshot,
        )
        if snapshot.is_complete and self._active_practice_view().session.is_persisted:
            # Saving from the final translation counts as a finish even without a dialog.
            self._record_result_change(snapshot)
        self.current_practice_saved = True
        self._attach_sentence_attempts()
        self._refresh_history()
        self._refresh_statistics()
        self._refresh_special_practice_page()

    def _confirm_leave_practice(self) -> bool:
        if not self._flush_notebooks():
            return False
        if self.current_course_return is not None or self._retry_source:
            self._persist_current_practice()
            return True
        if self.current_practice_saved or self.current_material is None or self._active_practice_view().session is None:
            self._persist_current_practice()
            return True
        snapshot = self._active_snapshot()
        if snapshot.total_keystrokes == 0 and snapshot.position == self.current_material.resume_character_index:
            self.current_practice_saved = True
            return True
        answer = QMessageBox.question(
            self,
            "结束练习",
            "退出前是否保存当前进度？",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if answer == QMessageBox.StandardButton.Cancel:
            return False
        if answer == QMessageBox.StandardButton.Save:
            self._persist_current_practice()
        else:
            self.current_practice_saved = True
        return True

    def _record_result_change(self, snapshot):
        view = self._active_practice_view()
        learning = view.learning if view is self.sentence_practice_view else None
        try:
            return record_result(
                self.context.database, self.current_material, view.session, snapshot,
                course=self.current_course_return,
                retry_source=self._retry_source,
                sentences=learning.sentences if learning else None,
                idle_seconds=learning.idle_pause_seconds if learning else view.session.idle_pause_seconds,
            )
        except Exception as exc:
            # This optional comparison must never prevent leaving a finished exercise.
            self._logger.warning("result comparison unavailable: %s", type(exc).__name__)
            return None

    def _present_result(self, snapshot, **options) -> str:
        retry = self._build_retry_errors_material()
        review = None
        if self.current_material and self.current_material.practice_type == "course_paragraph" and self.current_course_return:
            from english_typing_trainer.ui.paragraph_review import ParagraphReview

            review = ParagraphReview(self.context, self.current_course_return, self.current_material.section_text,
                                     self.settings.tts_speed, self._request_speech_internal)
            options["review"] = review
        dialog = ResultDialog(
            self._active_practice_view().session, snapshot,
            allow_retry_errors=retry is not None,
            retry_sentences=bool(retry and retry.practice_type == "sentence_retry"),
            change=self._record_result_change(snapshot), parent=self, **options,
        )
        dialog.exec()
        if review is not None:
            if self._active_speech_control is review.controls:
                self.audio_playback.stop()
                self._active_speech_control = None
                self._active_speech_text = ""
                self._active_speech_ref = None
            dialog.deleteLater()
        if dialog.action == "retry_errors" and retry is not None:
            origin = self._retry_source or self.current_material
            self._begin_practice(
                retry, course_return=self.current_course_return,
                retry_source=origin if retry.practice_type == "sentence_retry" else None,
            )
            return "retry_errors"
        return dialog.action

    def _handle_session_completed(self, snapshot) -> None:
        if not self._flush_notebooks():
            return
        if self.current_material is None or self._active_practice_view().session is None:
            return
        if self.current_course_session is not None:
            self._handle_course_session_completed(snapshot)
            return
        if self.current_material.practice_type in {"course_paragraph", "sentence_retry"}:
            self._handle_drill_completed(snapshot)
            return
        next_material = self.context.practice_service.save_completed_session(
            self.current_material,
            self._active_practice_view().session,
            snapshot,
        )
        self.current_practice_saved = True
        self._attach_sentence_attempts()
        if self.current_material.practice_set_id is not None:
            self.context.special_practice_service.note_set_practiced(self.current_material.practice_set_id)
        correct_words=self._count_correct_words(self._active_practice_view().session)
        self.context.learning_time_tracker.activity("correct_words",related_article_id=self.current_material.article_id,metadata={"count":correct_words})
        self.context.learning_time_tracker.activity("section_completed",related_article_id=self.current_material.article_id)
        self._pause_learning()
        review_changes = []
        if self.current_material.practice_type == "vocabulary_review" and self.current_material.practice_set_id is not None:
            mistaken = {
                self.context.normalization_service.normalize(error.word)
                for error in self._active_practice_view().session.errors
                if self.context.normalization_service.normalize(error.word)
            }
            review_changes = self.context.special_practice_service.apply_review_results(
                self.current_material.practice_set_id,
                mistaken_words=mistaken,
                completed=True,
            )
        self._refresh_history()
        self._refresh_statistics()
        self._refresh_special_practice_page()
        self._refresh_vocabulary_page()

        extra_lines = []
        if self.stack.currentWidget() is self.sentence_practice_view:
            timing = self.sentence_practice_view.learning.timing_snapshot()
            extra_lines.extend([
                f"总学习时间：{timing.total_elapsed_seconds:.1f} 秒",
                f"句间停留（含查词）：{timing.learning_seconds:.1f} 秒",
                f"自动暂停时间：{timing.idle_seconds:.1f} 秒",
                f"手动暂停时间：{timing.manual_paused_seconds:.1f} 秒",
            ])
        if review_changes:
            extra_lines.extend(
                f"{change['word']}：熟练度 {change['mastery_level']}，下次复习 {change['next_review_at']}"
                for change in review_changes[:6]
            )
        action = self._present_result(
            snapshot,
            has_next_section=next_material is not None,
            title="整句跟打完成" if self.current_material.practice_type == "saved_sentence" else "练习完成",
            extra_lines=extra_lines,
        )
        if action == "retry_errors":
            return
        if action == "next" and next_material is not None:
            self._begin_practice(next_material)
            return
        if action == "restart":
            restarted = replace(
                self.current_material, resume_character_index=0,
                completed_section_count=self.current_material.section_index,
            )
            self._begin_practice(restarted)
            return
        self._leave_practice_view()

    def _handle_drill_completed(self, snapshot) -> None:
        session = self.practice_view.session
        self.current_practice_saved = True
        self.context.learning_time_tracker.activity(
            "course_correct_words" if self.current_course_return else "correct_words",
            metadata={"count": self._count_correct_words(session)},
        )
        self._pause_learning()
        action = self._present_result(
            snapshot, has_next_section=False,
            title="错句重练完成" if self._retry_source else "整段跟打完成",
        )
        if action == "retry_errors":
            return
        if action == "restart":
            self._begin_practice(
                self.current_material, course_return=self.current_course_return, retry_source=self._retry_source,
            )
            return
        self._leave_practice_view()

    def _handle_course_session_completed(self, snapshot) -> None:
        course_session = self.current_course_session
        typing_session = self.sentence_practice_view.session
        if course_session is None or typing_session is None or course_session.settled:
            return
        course_session.settled = True
        self.current_practice_saved = True
        correct_words = self._count_correct_words(typing_session)
        self.context.learning_time_tracker.activity(
            "course_correct_words",
            metadata={"count": correct_words},
        )
        self.context.learning_time_tracker.activity(
            "course_lesson_completed", metadata={"accuracy": snapshot.accuracy})
        # activity() already accrued time up to completion. A second timed
        # event with this name would count the same lesson twice.
        self._pause_learning(count_elapsed=False)
        self._refresh_home_tasks()

        next_lesson = None
        extra_lines: list[str] = []
        try:
            lesson_progress = self.context.course_progress_service.get_lesson_progress(
                course_session.course_id,
                course_session.lesson_id,
            )
            course_progress = self.context.course_progress_service.get_course_progress(
                course_session.course_id
            )
            next_lesson = self.context.course_progress_service.get_next_lesson(
                course_session.course_id
            )
            extra_lines.extend(
                [
                    f"Day 进度：{lesson_progress.completed_required_items}/{lesson_progress.total_required_items}",
                    f"课程总进度：{course_progress.completion_percentage:.0f}%",
                ]
            )
        except Exception as exc:
            self._handle_course_state_error("刷新课程进度失败", None, exc)
            extra_lines.append("课程进度暂时无法刷新，请返回课程页重新加载。")
        if self.sentence_practice_view.learning is not None:
            timing = self.sentence_practice_view.learning.timing_snapshot()
            extra_lines.extend(
                [
                    f"总学习时间：{timing.total_elapsed_seconds:.1f} 秒",
                    f"句间停留（含查词）：{timing.learning_seconds:.1f} 秒",
                ]
            )
        self.course_page.reload()
        action = self._present_result(
            snapshot,
            has_next_section=next_lesson is not None,
            title="课程练习完成",
            allow_paragraph=bool(self.context.course_learning_service.get_typing_paragraph(
                course_session.course_id, course_session.lesson_id,
            )),
            extra_lines=extra_lines,
            next_button_text="学习下一课",
        )
        if action == "retry_errors":
            return
        if action == "paragraph":
            self._start_course_paragraph(course_session.course_id, course_session.lesson_id)
            return
        if action == "next" and next_lesson is not None:
            self._start_course_lesson(
                course_session.course_id,
                next_lesson.lesson_id,
                "recommended",
            )
            return
        if action == "restart":
            self._start_course_lesson(
                course_session.course_id,
                course_session.lesson_id,
                "review",
            )
            return
        self._leave_practice_view()

    @staticmethod
    def _count_correct_words(session) -> int:
        typed={item.position:item.is_correct for item in session.typed_characters}
        count=0
        for match in re.finditer(r"[A-Za-z]+(?:['’][A-Za-z]+)*(?:-[A-Za-z]+)*",session.content):
            positions=range(match.start(),match.end())
            if all(position in typed and typed[position] for position in positions):count+=1
        return count

    def _build_retry_errors_material(self) -> PracticeMaterial | None:
        view = self._active_practice_view()
        if view.session is None or self.current_material is None or not view.session.errors:
            return None
        if self.current_material.practice_type in {
            "article", "article_section", "context_sentences", "saved_sentence",
            "course_lesson", "course_paragraph", "sentence_retry",
        }:
            sentences = view.sentences if view is self.sentence_practice_view else None
            lines = mistaken_sentences(
                view.session, sentences,
                retry_lines=self.current_material.source_items
                if self.current_material.practice_type == "sentence_retry" else None,
            )
            if not lines:
                return None
            return PracticeMaterial(
                article_id=None, article_title="错句重练", section_id=None, section_index=0, section_count=1,
                section_text="\n".join(lines), practice_type="sentence_retry", source_items=lines,
                speed_mode=view.session.speed_mode,
            )
        wrong_words = [
            self.context.normalization_service.normalize(error.word)
            for error in self._active_practice_view().session.errors
            if self.context.normalization_service.normalize(error.word)
        ]
        if not wrong_words:
            return None
        display_words = [word for word, _ in Counter(wrong_words).most_common()]
        text = "\n".join(display_words)
        return PracticeMaterial(
            article_id=None,
            article_title="本次错词重练",
            section_id=None,
            section_index=0,
            section_count=1,
            section_text=text,
            practice_type="mixed_review",
            source_items=display_words,
        )

    def _generate_special_preview(self, payload: dict) -> None:
        if self.stack.currentWidget() is not self.special_practice_page:
            self._show_special_practice()
        mode = payload["mode"]
        generated = None
        if mode == "error_words":
            generated = self.context.special_practice_service.generate_error_word_set(
                range_key=payload["range_key"],
                word_count=payload["count"],
                repeat_count=payload["repeat_count"],
                arrangement=payload["arrangement"],
            )
        elif mode == "error_characters":
            generated = self.context.special_practice_service.generate_error_character_set(
                range_key=payload["range_key"],
                top_count=payload["count"],
            )
        elif mode == "context_sentences":
            generated = self.context.special_practice_service.generate_context_sentence_set(
                range_key=payload["range_key"],
                sentence_count=payload["count"],
            )
        elif mode == "vocabulary_review":
            generated = self.context.special_practice_service.generate_vocabulary_review_set(
                due_only=False,
                limit=payload["count"],
            )
        if generated is None:
            self.preview_special_material = None
            self.special_practice_page.set_preview("", "当前条件下还没有可生成的练习内容。")
            return
        self.preview_special_material = generated.material
        self.special_practice_page.set_preview(generated.preview_text, generated.message)
        self._refresh_special_practice_page()

    def _start_preview_special_practice(self) -> None:
        if self.preview_special_material is None:
            QMessageBox.information(self, "没有预览内容", "先生成预览，再开始练习。")
            return
        self._persist_current_practice()
        self._begin_practice(self.preview_special_material)

    def _start_saved_special_practice(self, practice_set_id: int) -> None:
        self._persist_current_practice()
        material = self.context.special_practice_service.get_material_for_set(practice_set_id)
        self._begin_practice(material)

    def _add_vocabulary_word(self, word: str) -> None:
        try:
            result=self.context.vocabulary_learning_service.collect(word,typing_target_count=self.settings.vocabulary_typing_count)
        except ValueError as exc:
            QMessageBox.warning(self, "无效单词", str(exc))
            return
        self._reactivate(result)
        self.vocabulary_page.shelf.select("daily")
        self.vocabulary_page.switch_book()
        message=self._vocabulary_collection_message(result)
        self.vocabulary_page.set_status_message(message)
        self._show_vocabulary_added(result.context.practice_word,message)
        if result.entry.id and self.settings.vocabulary_auto_enrich: self._start_vocabulary_enrichment(result.entry.id,result.context.id)

    def _save_vocabulary_item(self, item_id: int, meaning: str, note: str) -> None:
        self.context.special_practice_service.update_vocabulary_details(item_id, meaning, note)
        self._refresh_vocabulary_page()
        self.vocabulary_page.set_status_message("释义和备注已保存。")

    def _set_vocabulary_archived(self, item_id: int, archived: bool) -> None:
        self.context.special_practice_service.set_vocabulary_archived(item_id, archived)
        self._refresh_vocabulary_page()
        self._refresh_special_practice_page()
        self.vocabulary_page.set_status_message("生词状态已更新。")

    def _set_vocabulary_mastery(self, item_id: int, mastered: bool) -> None:
        if item_id < 0:
            self._set_sense_mastery(-item_id, mastered)
            return
        self._set_vocabulary_mastery_many([item_id], mastered)

    def _show_drill_mastery(self, context_id):
        books = getattr(self, "books", None)
        sense = books.sense_for.get(context_id) if books else None
        page = self.word_learning_page
        if sense and books.by_id[sense.sample.entry_id]["sense_count"] > 1:
            page.sense_id = sense.anchor
            page.mastery_button.setText("重新加入复习" if sense.mastered else "已掌握")
            page.sense_mastered = sense.mastered
        else:
            page.sense_id = None

    def _set_sense_mastery(self, context_id, mastered):
        books = WordBooks(self.context)
        sense = books.sense_for.get(context_id)
        if not sense or sense.mastered == mastered:
            return
        books.set_sense_mastered(context_id, mastered)
        self._after_word_change()
        self._undo_sense = (context_id, sense.mastered)
        card = getattr(self, "dictionary_card", None)
        bar = self.vocabulary_page.undo_bar
        if card and card.isVisible():
            bar = card.drawer.undo_bar if card.drawer.isVisible() else card.undo_bar
        bar.offer(f"「{sense.sample.meaning}」已{'掌握' if mastered else '恢复复习'}，各单词本已同步。")

    def _set_vocabulary_mastery_many(self, item_ids: list[int], mastered: bool) -> None:
        books = WordBooks(self.context)
        repo = books.vocab.repository
        before = [repo.get_state(i) for i in books.expand(item_ids)]
        books.set_mastered(item_ids, mastered)
        self._after_word_change()
        if mastered:
            self._undo_states = [s for s in before if s and s.status != "mastered"]
            card = getattr(self, "dictionary_card", None)
            bar = self.vocabulary_page.undo_bar
            if card and card.isVisible():
                bar = card.drawer.undo_bar if card.drawer.isVisible() else card.undo_bar
            bar.offer("已掌握，所有单词本已同步。")
        else:
            self.vocabulary_page.set_status_message("已重新加入复习。")

    def _undo_mastery(self):
        if self._undo_sense:
            cid, flag = self._undo_sense
            books = WordBooks(self.context)
            if cid in books.sense_for:
                books.set_sense_mastered(cid, flag)
            self._after_word_change()
            return
        repo = self.context.vocabulary_learning_service.repository
        with self.context.database.transaction() as db:
            for state in self._undo_states:
                current = repo.get_state(state.vocabulary_entry_id)
                if current and current.status == "mastered":
                    current.status, current.mastered_at = state.status, state.mastered_at
                    repo.update_state(db, current)
        self._after_word_change()

    def _after_word_change(self):
        self._undo_states = []
        self._undo_sense = None
        self.vocabulary_page.undo_bar.hide()
        card = getattr(self, "dictionary_card", None)
        if card:
            card.drawer.undo_bar.hide()
            card.undo_bar.hide()
        self._refresh_vocabulary_page()
        self._refresh_daily_learning()
        if self.stack.currentWidget() is self.special_practice_page:
            self._refresh_special_practice_page()
        elif self.stack.currentWidget() is self.home_page:
            self._refresh_home_tasks()
        drill = self.word_learning_page
        if drill.isVisible() and drill.entry:
            drill.refresh_mastery(self.context.vocabulary_learning_service.repository.get_state(drill.entry.id))
            if drill.current_context:
                self._show_drill_mastery(drill.current_context.id)
        view = self.sentence_practice_view
        if view.translation_scroll.isVisible():
            view.review.refresh_saved()

    def _reactivate(self, result):
        item_id = result.entry.id
        if result.entry_created:
            return False
        books = WordBooks(self.context)
        row = books.by_id[item_id]
        if row["sense_count"] > 1:
            sense = books.sense_for[result.context.id]
            if sense.mastered and not result.context_created:
                self._set_sense_mastery(sense.anchor, False)
                return True
            return False
        if result.context_created and result.context.source_sentence:
            # Another sentence for an existing sense is a new source only.
            return False
        state = self.context.vocabulary_learning_service.repository.get_state(item_id)
        if state and state.status == "mastered":
            self._set_vocabulary_mastery(item_id, False)
            return True
        return False

    def _collect_selected_word(self, text: str, start: int, end: int) -> None:
        if self.current_course_session is not None:
            item = self._current_course_capability_item()
            if item is None:
                return
            try:
                result = self.context.course_capability_service.collect_word(
                    item.ref,
                    text,
                    start_offset=start,
                    end_offset=end,
                    typing_target_count=self.settings.vocabulary_typing_count,
                )
                self._store_review_gloss(result)
                self._reactivate(result)
                message=self._vocabulary_collection_message(result)
                self._refresh_vocabulary_page()
                self._show_vocabulary_added(result.context.practice_word, message, result.context.id)
                self._enrich_collection(result)
            except Exception as exc:
                QMessageBox.warning(self, "课程词汇不可用", str(exc))
            self.sentence_practice_view._restore_focus()
            return
        view=self._active_practice_view(); sentence=""; article_sentence_id=None; local_start=start
        source = self._retry_source or self.current_material
        content_ref = None
        if view is self.sentence_practice_view and view.current_sentence:
            current=view.current_sentence; sentence=current.normalized_text; article_sentence_id=current.id
        elif self.current_course_return and self.current_material:
            # A passage can be independent of every lesson sentence. In that case
            # collect just the word, never the whole passage as an article context.
            local_start = 0
            content = self.current_material.section_text
            for item in self.context.course_capability_service.lesson_items(*self.current_course_return):
                offset = content.rfind(item.text, 0, start + len(item.text))
                if 0 <= offset <= start < end <= offset + len(item.text):
                    content_ref = item.ref
                    local_start = start - offset
                    break
        elif self._retry_source and self.current_material:
            content = self.current_material.section_text
            line_start = content.rfind("\n", 0, start) + 1
            sentence = content[line_start:].partition("\n")[0]
            local_start = start - line_start
            if source.section_id is not None:
                originals = self.context.sentence_service.ensure_for_section(source.section_id)
                article_sentence_id = next((s.id for s in originals if s.text == sentence), None)
        elif self.current_material:
            sentence=self.current_material.section_text
            if self.current_material.section_id:
                sentences=self.context.sentence_service.ensure_for_section(self.current_material.section_id)
                leading_whitespace=len(self.current_material.section_text)-len(self.current_material.section_text.lstrip())
                section_start=sentences[0].start_offset-leading_whitespace if sentences else 0
                for item in sentences:
                    a=item.start_offset-section_start; b=item.end_offset-section_start
                    if a<=start<b: sentence=item.normalized_text; article_sentence_id=item.id; local_start=start-a; break
        try:
            result=self.context.vocabulary_learning_service.collect(text,sentence=sentence,
                article_id=source.article_id if source else None, content_ref=content_ref,
                article_sentence_id=article_sentence_id,start_offset=local_start,end_offset=local_start+len(text),
                typing_target_count=self.settings.vocabulary_typing_count)
        except ValueError as exc:
            QMessageBox.information(self,"收藏单词",str(exc)); view._restore_focus(); return
        self._store_review_gloss(result)
        self._reactivate(result)
        message=self._vocabulary_collection_message(result)
        self._refresh_vocabulary_page()
        self._show_vocabulary_added(result.context.practice_word, message, result.context.id)
        view._restore_focus()
        self._enrich_collection(result)

    def _enrich_collection(self, result):
        if not self.settings.vocabulary_auto_enrich or not result.entry.id:
            return
        ctx = result.context
        review = self.sentence_practice_view.review
        if review.isVisible() and not review.paragraph:
            token = next((w for w in review.words if w.context_id == ctx.id), None)
            if token:
                self._request_inline_gloss(token)
        elif (not review.isVisible() and not ctx.is_manual and ctx.source_sentence
              and " " not in ctx.source_word and self.current_course_return is None):
            # Reading and preview selections can also have a single known
            # source. Never send an unsegmented section or a practice passage.
            row = self.books.by_id.get(result.entry.id)
            source = next((s for s in row["sources"] if s.context_id == ctx.id), None) if row else None
            if (source and not source.meaning and len(source.text) <= 500
                    and len(SentenceSegmentationService().split(source.text)) == 1):
                self._start_context_gloss(ctx, source.text, origin="star")
        self._start_vocabulary_enrichment(result.entry.id, ctx.id)

    def _store_review_gloss(self, result, meaning=""):
        review = self.sentence_practice_view.review
        if not meaning and review.isVisible():
            meaning = review.meaning_for(result.context.source_word)
        if meaning:
            with self.context.database.transaction() as db:
                db.execute("""UPDATE vocabulary_contexts SET contextual_meaning_zh=?
                    WHERE id=? AND is_manual=0 AND contextual_meaning_zh=''""", (meaning, result.context.id))

    @staticmethod
    def _vocabulary_collection_message(result) -> str:
        if result.entry_created:
            return "已加入生词本。"
        if result.context_created:
            return "已加入新的来源句。"
        return "该单词已收藏。"

    def _show_vocabulary_added(self, word: str, message: str, context_id=None) -> None:
        review = self.sentence_practice_view.review
        if review.isVisible() and not review.paragraph:
            review.mark_saved(word, context_id)
            # The inline star already confirms the save. Keep notebook controls clear.
            if review.is_saved(word):
                return
        self.vocabulary_quick_access.show_added(word,message)
        self._position_vocabulary_quick_access()

    def _position_vocabulary_quick_access(self) -> None:
        if not hasattr(self,"vocabulary_quick_access"):
            return
        self.vocabulary_quick_access.position_in_parent()

    def resizeEvent(self,event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._position_vocabulary_quick_access()

    def _start_vocabulary_enrichment(self, entry_id: int, context_id: int | None, *, force: bool=False) -> None:
        entry = self.context.vocabulary_learning_service.repository.get_entry(entry_id)
        if entry and " " in entry.normalized_word:
            return
        if entry_id in self._pending_saved_words.values():
            self._update_word_enrichment_status(entry_id, context_id)
            return
        entry=self.context.vocabulary_learning_service.repository.get_entry(entry_id)
        context=self.context.vocabulary_learning_service.repository.get_context(context_id) if context_id else None
        not_found_fresh=entry and entry.dictionary_status=="not_found" and entry.dictionary_fetched_at and (datetime.now()-entry.dictionary_fetched_at).days<7
        if entry and not force and (entry.dictionary_status=="ready" or not_found_fresh):
            self._update_word_enrichment_status(entry_id,context_id); return
        if (entry_id,"dictionary") in self._enrichment_loading:return
        if self._is_current_word(entry_id,context_id):self._handle_learning_update(self.context.learning_time_tracker.suspend_for_network())
        self._enrichment_errors.pop((entry_id,"dictionary"),None); self._enrichment_loading.add((entry_id,"dictionary")); self._update_word_enrichment_status(entry_id,context_id)
        task=VocabularyTask(lambda:self.context.vocabulary_learning_service.lookup_dictionary(entry_id,FreeDictionaryProvider()))
        self._vocabulary_workers.add(task)
        task.signals.completed.connect(lambda result,t=task:self._dictionary_enriched(entry_id,context_id,result,t))
        task.signals.failed.connect(lambda error,t=task:self._vocabulary_task_failed(entry_id,context_id,"dictionary",error,t))
        self._thread_pool.start(task)

    def _dictionary_enriched(self,entry_id,context_id,result,task):
        self._vocabulary_workers.discard(task); self._enrichment_loading.discard((entry_id,"dictionary")); self.context.vocabulary_learning_service.apply_dictionary_result(entry_id,result); self._refresh_vocabulary_page()
        self._refresh_open_word_details(entry_id,context_id); self._update_word_enrichment_status(entry_id,context_id)

    def _start_word_explanation(self,context_id:int, *, force: bool=False):
        if context_id in self._review_gloss_tasks:
            return
        try:
            payload,context=self.context.vocabulary_learning_service.build_explanation_request(context_id)
            if context.is_manual or (context.ai_status in {"ready","failed"} and not force):
                self._update_word_enrichment_status(context.vocabulary_entry_id,context_id); return
            provider = text_provider(self.context, self.settings, "word", DeepSeekWordExplanationProvider)
        except Exception as exc:
            entry_id=context.vocabulary_entry_id if "context" in locals() else 0
            if entry_id:self._enrichment_errors[(entry_id,"ai")]=str(exc); self._update_word_enrichment_status(entry_id,context_id)
            return
        entry_id=context.vocabulary_entry_id
        if (entry_id,"ai") in self._enrichment_loading:return
        if self._is_current_word(entry_id,context_id):self._handle_learning_update(self.context.learning_time_tracker.suspend_for_network())
        self._enrichment_errors.pop((entry_id,"ai"),None); self._enrichment_loading.add((entry_id,"ai")); self._update_word_enrichment_status(entry_id,context_id)
        task=VocabularyTask(lambda:provider.explain(**payload)); self._vocabulary_workers.add(task)
        task.signals.completed.connect(lambda result,t=task:self._word_explained(context_id,result,t)); task.signals.failed.connect(lambda error,t=task:self._vocabulary_task_failed(entry_id,context_id,"ai",error,t)); self._thread_pool.start(task)

    def _word_explained(self,context_id,result,task):
        self._vocabulary_workers.discard(task); context=self.context.vocabulary_learning_service.repository.get_context(context_id)
        if not context:return
        entry_id=context.vocabulary_entry_id; self._enrichment_loading.discard((entry_id,"ai")); self.context.vocabulary_learning_service.apply_explanation_result(context_id,result); self._refresh_vocabulary_page()
        context=self.context.vocabulary_learning_service.repository.get_context(context_id)
        if context:
            self._refresh_open_word_details(context.vocabulary_entry_id,context_id)
            self._update_word_enrichment_status(context.vocabulary_entry_id,context_id)
            self._display_context_gloss(context_id, context)

    def _vocabulary_task_failed(self,entry_id:int,context_id:int|None,kind:str,error,task):
        self._vocabulary_workers.discard(task); self._enrichment_loading.discard((entry_id,kind)); self._enrichment_errors[(entry_id,kind)]=error
        if kind=="ai" and context_id:self.context.vocabulary_learning_service.mark_explanation_failed(context_id)
        self._update_word_enrichment_status(entry_id,context_id)

    def _open_word_learning(self,entry_id:int):
        rows=self._current_vocabulary_rows(); ids=[]
        for row in rows:
            if row.get("status")=="mastered":continue
            item_id=row.get("id")
            if not item_id and row.get("display_word"):
                source=row.get("source_sentence","") or ""; local=max(source.find(row["display_word"]),0)
                collected=self.context.vocabulary_learning_service.collect(row["display_word"],sentence=source,article_id=self.current_vocabulary_article_id,start_offset=local,end_offset=local+len(row["display_word"]),typing_target_count=self.settings.vocabulary_typing_count)
                item_id=collected.entry.id
            if item_id:ids.append(int(item_id))
        ids=[entry_id]+[item for item in ids if item!=entry_id]
        items=[]
        selection = {r["id"]:r for r in rows}
        for item_id in ids:
            row = selection.get(item_id, {})
            preferred = row.get("selected_sources", ())
            target = preferred[0].entry_id if preferred else item_id
            entry,contexts,state=self.context.vocabulary_learning_service.detail(target)
            if preferred:
                by_id = {c.id: c for c in contexts}
                contexts = [by_id[s.context_id] for s in preferred if s.context_id in by_id and s.entry_id == target]
            if entry and state:items.append((entry,self._with_book_glosses(target, contexts),state))
        if not items:return
        self.word_learning_page.load_queue(items); self.stack.setCurrentWidget(self.word_learning_page); self.sidebar.hide()
        if self.word_learning_page.entry:self._ensure_current_word_enrichment(self.word_learning_page.entry.id)

    def _with_book_glosses(self, entry_id, contexts):
        row = self.books.by_id.get(entry_id) if getattr(self, "books", None) else None
        sources = {s.context_id: s for s in row["sources"]} if row else {}
        return [replace(c, contextual_meaning_zh=sources[c.id].meaning, contextual_part_of_speech=sources[c.id].pos)
                if c.id in sources and not c.is_manual
                else c for c in contexts]

    def _current_vocabulary_rows(self):
        return list(getattr(self.vocabulary_page,"_rows",[]))

    def _is_current_word(self,entry_id:int,context_id:int|None) -> bool:
        if self.stack.currentWidget() is not self.word_learning_page or not self.word_learning_page.entry or self.word_learning_page.entry.id!=entry_id:return False
        return context_id is None or (self.word_learning_page.current_context and self.word_learning_page.current_context.id==context_id)

    def _refresh_open_word_details(self,entry_id:int,context_id:int|None=None):
        if not self._is_current_word(entry_id,context_id):return
        entry,contexts,state=self.context.vocabulary_learning_service.detail(entry_id)
        if entry and state:
            by_id = {c.id: c for c in contexts}
            ordered = [by_id[c.id] for c in self.word_learning_page.contexts if c.id in by_id]
            self.word_learning_page.update_details(entry, self._with_book_glosses(entry_id, ordered), state)

    def _update_word_enrichment_status(self,entry_id:int,context_id:int|None) -> None:
        if not self._is_current_word(entry_id,context_id):return
        entry=self.context.vocabulary_learning_service.repository.get_entry(entry_id); context=self.context.vocabulary_learning_service.repository.get_context(context_id) if context_id else None
        if not entry:return
        loading_dict = (entry_id, "dictionary") in self._enrichment_loading or entry_id in self._pending_saved_words.values()
        loading_ai = (entry_id, "ai") in self._enrichment_loading or context_id in self._review_gloss_tasks
        dict_error=self._enrichment_errors.get((entry_id,"dictionary")); ai_error=self._enrichment_errors.get((entry_id,"ai"))
        if dict_error or ai_error:
            detail="；".join(filter(None,("词典获取失败" if dict_error else "","中文讲解获取失败" if ai_error else "")))
            if ai_error and "Key" in ai_error:self.word_learning_page.set_enrichment_status("未配置单词查询密钥",True)
            else:self.word_learning_page.set_enrichment_status(f"{detail}，可重试",True)
            return
        labels=[]
        if loading_dict:labels.append("正在获取词典")
        elif entry.dictionary_status=="not_found":labels.append("词典未找到")
        elif entry.dictionary_status=="ready":labels.append("词典已完成")
        if context:
            if loading_ai:labels.append("正在获取中文讲解")
            elif context.ai_status=="failed":labels.append("中文讲解获取失败")
            elif context.ai_status=="ready":labels.append("中文讲解已完成")
        self.word_learning_page.set_enrichment_status("；".join(labels) or "等待获取",False)

    def _retry_current_word_enrichment(self,entry_id:int,context_id:int|None) -> None:
        repository = self.context.vocabulary_learning_service.repository
        entry = repository.get_entry(entry_id)
        context = repository.get_context(context_id) if context_id else None
        self._enrichment_errors.pop((entry_id, "dictionary"), None)
        self._enrichment_errors.pop((entry_id, "ai"), None)
        if entry and entry.dictionary_status != "ready":
            self._start_vocabulary_enrichment(entry_id, context_id, force=True)
        if context and not context.is_manual and context.ai_status != "ready":
            self._start_word_explanation(context_id, force=True)
        self._update_word_enrichment_status(entry_id, context_id)

    def _ensure_current_word_enrichment(self,entry_id:int):
        entry,contexts,_=self.context.vocabulary_learning_service.detail(entry_id)
        if not entry:return
        context_id=contexts[0].id if contexts else None
        if self.settings.vocabulary_auto_enrich:
            self._start_vocabulary_enrichment(entry_id,context_id)
            if context_id:self._start_word_explanation(context_id)

    def _ensure_current_context_enrichment(self,context_id:int):
        page=self.word_learning_page
        if not page.entry or not self.settings.vocabulary_auto_enrich:return
        self._start_vocabulary_enrichment(page.entry.id,context_id)
        self._start_word_explanation(context_id)

    def _record_vocabulary_attempt(self,attempt:VocabularyAttempt):
        self.context.vocabulary_learning_service.record_attempt(attempt)
        if self.word_learning_page.entry:
            self.word_learning_page.state=self.context.vocabulary_learning_service.repository.get_state(self.word_learning_page.entry.id)
            if self.word_learning_page.queue:self.word_learning_page.queue[self.word_learning_page.queue_index]=(self.word_learning_page.entry,self.word_learning_page.contexts,self.word_learning_page.state)
            self.word_learning_page._update_prompt()

    def _play_vocabulary_word(self,entry_id:int):
        row = next((r for r in self._current_vocabulary_rows() if r["id"] == entry_id), {})
        sources = row.get("selected_sources", ())
        source = sources[0] if sources else None
        entry, contexts, _ = self.context.vocabulary_learning_service.detail(source.entry_id if source else entry_id)
        if entry:
            selected = next((c for c in contexts if not source or c.id == source.context_id), None)
            self._play_word_from_learning(entry, selected)

    def _play_word_from_learning(self,entry,context,focus_widget=None,speed=None):
        from english_typing_trainer.services.dictionary_provider import parse_dictionary_payload
        if context and (target := context.practice_word) and target != entry.display_word:
            entry = replace(entry, display_word=target)
        audio_url=""
        if (self.settings.vocabulary_audio_preference == "dictionary"
                and entry.normalized_word == entry.display_word.casefold()
                and isinstance(entry.dictionary_payload, list) and entry.dictionary_payload):
            try:audio_url=parse_dictionary_payload(entry.normalized_word,entry.dictionary_payload).audio_url
            except Exception:pass
        playback_speed = self.settings.tts_speed if speed is None else speed
        if audio_url:
            task=VocabularyTask(lambda:self.context.dictionary_audio_service.get_or_download(audio_url,entry.display_word)); self._vocabulary_workers.add(task)
            if focus_widget is self.fsrs_review_page:
                self._review_audio_task = task
                focus_widget.set_state("loading")
            task.signals.completed.connect(lambda audio,t=task,w=focus_widget:self._dictionary_audio_ready(audio,t,w)); task.signals.failed.connect(lambda _error,t=task,w=focus_widget,s=playback_speed:self._dictionary_audio_fallback(entry.display_word,t,w,s)); self._thread_pool.start(task)
        elif focus_widget is self.fsrs_review_page:
            self._request_speech(entry.display_word,playback_speed,focus_widget)
        else:self._request_speech(entry.display_word,playback_speed)

    def _dictionary_audio_ready(self,audio,task,focus_widget=None):
        self._vocabulary_workers.discard(task)
        if focus_widget is self.fsrs_review_page and task is not self._review_audio_task:
            return
        self.context.tts_service.mark_played(audio.cache_key)
        self.audio_playback.toggle(audio.file_path)
        if focus_widget is not self.fsrs_review_page:
            (focus_widget or self.word_learning_page.input).setFocus()

    def _dictionary_audio_fallback(self,word,task,focus_widget=None,speed=None):
        self._vocabulary_workers.discard(task)
        if focus_widget is self.fsrs_review_page and task is not self._review_audio_task:
            return
        self._request_speech(word,self.settings.tts_speed if speed is None else speed,
                             focus_widget if focus_widget is self.fsrs_review_page else None)

    def _delete_vocabulary_entry(self,entry_id:int):
        self._delete_vocabulary_entries([entry_id])

    def _delete_vocabulary_entries(self, entry_ids: list[int]) -> None:
        count = len(entry_ids)
        message = "确定删除该词条、来源和学习记录吗？" if count == 1 else f"确定删除选中的 {count} 个单词及其来源和学习记录吗？"
        if QMessageBox.question(self, "删除单词", message) != QMessageBox.StandardButton.Yes:
            return
        self.context.vocabulary_learning_service.delete_many(entry_ids)
        self._refresh_vocabulary_page()
        self.vocabulary_page.set_status_message(f"已删除 {count} 个单词。")

    def _review_single_vocabulary(self, item_id: int) -> None:
        generated = self.context.special_practice_service.generate_vocabulary_review_set(due_only=False, item_ids=[item_id])
        if generated is None:
            QMessageBox.information(self, "无法开始复习", "这个单词暂时无法载入复习。")
            return
        self.preview_special_material = generated.material
        self.special_practice_page.set_preview(generated.preview_text, generated.message)
        self._begin_practice(generated.material)

    def _show_session_detail(self, session_id: int) -> None:
        session_row, error_rows = self.context.history_service.get_session_detail(session_id)
        if session_row is None:
            QMessageBox.information(self, "记录不存在", "这条练习记录已不存在。")
            self._refresh_history()
            return
        dialog = SessionDetailDialog(session_row, error_rows, self)
        dialog.exec()

    def _delete_session(self, session_id: int) -> None:
        answer = QMessageBox.question(self, "删除练习记录", "删除后将同时移除该次练习的详细错误记录。")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.context.history_service.delete_session(session_id)
        self._refresh_history()
        self._refresh_statistics()

    def _pause_for_dictionary(self) -> None:
        view = self.stack.currentWidget()
        if view in (self.practice_view, self.sentence_practice_view) and self._lookup_view is None:
            self._lookup_view, self._lookup_session = view, view.session
            view.begin_lookup()
        self._handle_learning_update(self.context.learning_time_tracker.stop())

    def _finish_dictionary_pause(self) -> None:
        view, session = self._lookup_view, self._lookup_session
        self._lookup_view = self._lookup_session = None
        if view is not None and view is self.stack.currentWidget() and view.session is session:
            view.end_lookup()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and getattr(self, "_lookup_view", None):
            # A pinned dictionary may stay open while the learner returns to typing.
            self._finish_dictionary_pause()

    def _lookup_excerpt(self, word, label):
        shelf = self.learning_content_page.shelf
        zh = shelf.translation.text() if label is shelf.current else ""
        rect = QRect(label.mapToGlobal(QPoint()), label.size())
        self._lookup_in_context(word, label.text(), label.selectionStart(), rect, zh)

    def _lookup_review_word(self, word, review, start):
        box = review.boxes[review.lookup_index]
        rect = QRect(review.mapToGlobal(box.topLeft()), box.size())
        self._lookup_in_context(word, review.source, start, rect, review.options.get("translation", ""))

    def _lookup_browser(self, browser):
        cursor = browser.textCursor()
        text = browser.toPlainText()
        start = cursor.selectionStart()
        word = self.context.normalization_service.clean(cursor.selectedText())
        if not word:
            return
        zh = ""
        if browser is self.sentence_practice_view.listening.source:
            zh = self.sentence_practice_view.listening.translation
        if browser is self.sentence_practice_view.text_browser:
            view = self.sentence_practice_view
            if view._course_mode and view.learning.current_index < len(view._course_translations):
                zh = view._course_translations[view.learning.current_index]
        if browser is self.practice_view.text_browser:
            zh = next((value for left, right, value in self.practice_view._translation_hints
                       if left <= start < right), "")
        box = browser.cursorRect(cursor)
        rect = QRect(browser.viewport().mapToGlobal(box.topLeft()), box.size()).adjusted(-90, -4, 16, 4)
        self._lookup_in_context(word, text, start, rect, zh)

    def _lookup_in_context(self, word, text, start, rect, translation=""):
        from english_typing_trainer.services.sentence_segmentation import SentenceSegmentationService
        if not self.context.normalization_service.is_valid_word(word):
            return
        segment = next((s for s in SentenceSegmentationService().split(text)
                        if s.start_offset <= start < s.end_offset), None)
        if segment:
            if segment.text != text.strip():
                # An entire paragraph's translation cannot stand in for the picked sentence.
                view = self.sentence_practice_view
                if self.stack.currentWidget() is view and view._course_mode:
                    translation = next((zh for item, zh in zip(view.sentences, view._course_translations)
                                        if item.normalized_text == segment.normalized_text), "")
            if not translation:
                cached = self.context.translation_service.get(segment.sentence_hash)
                if cached and (cached.status == "completed" or cached.is_user_edited):
                    translation = cached.chinese_translation
            text = segment.text
        self._open_dictionary_card(anchor=rect)
        self.dictionary_card.query_selection(word, text, translation or "")

    def _dictionary_media_status(self, state):
        from PySide6.QtMultimedia import QMediaPlayer
        if (state == QMediaPlayer.EndOfMedia and self.dictionary_card.isVisible()
                and self._active_speech_control is self.dictionary_card.speech_controls):
            self.dictionary_card.read_next()

    def _open_dictionary_card(self, *, anchor=None) -> None:
        from english_typing_trainer.ui.dictionary_card import DictionaryCard
        if not hasattr(self, "dictionary_card"):
            self.dictionary_card = DictionaryCard(self.context, self._thread_pool, self)
            self.dictionary_card.installEventFilter(self)
            self.dictionary_card.mastery.connect(self._set_vocabulary_mastery)
            self.dictionary_card.drawer.undo_bar.requested.connect(self._undo_mastery)
            self.dictionary_card.undo_bar.requested.connect(self._undo_mastery)
            self.audio_playback.player.mediaStatusChanged.connect(self._dictionary_media_status)
            self.dictionary_card.return_requested.connect(self._return_from_dictionary)
            self.dictionary_card.save_word_requested.connect(self._save_dictionary_word)
            self.dictionary_card.dictionary_ready.connect(self._complete_saved_lookup)
            self.dictionary_card.save_sentence_requested.connect(self._save_dictionary_sentence)
            self.dictionary_card.speech_requested.connect(
                lambda text, speed, controls: self._request_speech_internal(text, speed, controls, None)
            )
            self.dictionary_card.stop_speech_requested.connect(self._stop_dictionary_speech)
        self._pause_for_dictionary()
        self.audio_playback.stop()
        self.dictionary_card.setStyleSheet(self.styleSheet())
        topic = self._active_practice_view().notebook.topic if self.stack.currentWidget() in (
            self.sentence_practice_view, self.practice_view) else None
        self.dictionary_card.sync_books(WordBooks(self.context), topic.book if topic else "all")
        self.dictionary_card.focus_lookup()
        if anchor is None and self.stack.currentWidget() in (self.sentence_practice_view, self.practice_view):
            browser = self.stack.currentWidget().text_browser
            anchor = QRect(browser.mapToGlobal(QPoint()), browser.size())
        if self.dictionary_card.isVisible():
            self.dictionary_card._remember()
        self.dictionary_card.position_for(anchor)
        self.dictionary_card.show()
        self.dictionary_card.raise_()
        self.dictionary_card.activateWindow()
        self.dictionary_card.focus_lookup()

    def _save_dictionary_word(self, word: str, meaning: str, example: str, translation: str) -> None:
        card = self.dictionary_card
        try:
            collected = self.context.vocabulary_learning_service.collect_dictionary_word(
                word, meaning, example, translation,
                dictionary=card.dictionary_result,
                typing_target_count=self.settings.vocabulary_typing_count,
            )
        except ValueError as exc:
            card.show_save_result(str(exc), False)
            return
        except Exception as exc:
            self._logger.warning("saving lookup word failed: %s", type(exc).__name__)
            card.show_save_result("暂时无法保存生词，请重试。", False)
            return
        if collected.entry_created:
            try:
                self.context.fsrs_review_service.ensure_entry_cards(collected.entry.id, collected.context.id)
            except Exception as exc:
                # DailyStudy also creates missing cards lazily at the first eligible review.
                self._logger.warning("deferred initial review cards: %s", type(exc).__name__)
        if collected.entry.dictionary_status != "ready" and card.dictionary_pending(word):
            self._pending_saved_words[word.casefold()] = collected.entry.id
        self._reactivate(collected)
        self._after_word_change()
        card.show_save_result(self._vocabulary_collection_message(collected))

    def _complete_saved_lookup(self, word: str, result) -> None:
        entry_id = self._pending_saved_words.pop(word.casefold(), None)
        if entry_id is None:
            return
        service = self.context.vocabulary_learning_service
        try:
            entry = service.repository.get_entry(entry_id)
            if entry is None or entry.dictionary_status == "ready":
                return
            if service.fill_dictionary_if_missing(word, result):
                self._enrichment_errors.pop((entry_id, "dictionary"), None)
                if self.stack.currentWidget() is self.vocabulary_page:
                    self._refresh_vocabulary_page()
                self._refresh_open_word_details(entry_id)
            else:
                self._enrichment_errors[(entry_id, "dictionary")] = "词典暂不可用"
            context = self.word_learning_page.current_context
            self._update_word_enrichment_status(entry_id, context.id if context else None)
        except Exception as exc:
            self._logger.warning("saving delayed dictionary result failed: %s", type(exc).__name__)

    def _save_dictionary_sentence(self, text: str, translation: str) -> None:
        card = self.dictionary_card
        try:
            created = self.vocabulary_page.save_sentence(text, translation)
        except ValueError as exc:
            card.show_save_result(str(exc), False)
            return
        except Exception as exc:
            self._logger.warning("saving lookup sentence failed: %s", type(exc).__name__)
            card.show_save_result("暂时无法收藏句子，请重试。", False)
            return
        if created and self.stack.currentWidget() is self.special_practice_page:
            self._refresh_special_practice_page()
        card.show_save_result("已加入收藏句子" if created else "这句话已收藏。")

    def _return_from_dictionary(self) -> None:
        review = self.sentence_practice_view.review
        review.lookup_index = -1
        review.update()
        self.raise_()
        self.activateWindow()
        QTimer.singleShot(0, self, self._finish_dictionary_pause)

    def _stop_dictionary_speech(self) -> None:
        if self._active_speech_control is not self.dictionary_card.speech_controls:
            return
        self._active_speech_text = ""
        self._active_speech_ref = None
        self._active_speech_control = None
        self.audio_playback.stop()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.settings_dialog.isVisible() and not self.settings_dialog.close():
            event.ignore()
            return
        if not self._confirm_leave_practice():
            event.ignore()
            return
        self.audio_playback.stop()
        if hasattr(self, "dictionary_card"):
            # Invalidate the current translation before its callbacks can queue
            # another segment. Closing the app must not activate it again.
            with QSignalBlocker(self.dictionary_card):
                self.dictionary_card.close()
        self._bulk_running = False
        self.reading_controller.shutdown()
        self._handle_learning_update(self.context.learning_time_tracker.stop())
        for worker in self._tts_workers:
            worker.cancel()
        for worker in self._proofreading_workers:
            worker.cancel()
        self._review_gloss_tasks.clear()
        self._thread_pool.clear()
        self._thread_pool.waitForDone(10000)
        super().closeEvent(event)
