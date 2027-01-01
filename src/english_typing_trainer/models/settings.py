from __future__ import annotations

from dataclasses import dataclass, field


DEFAULT_DAILY_GOAL_MINUTES = 30
OPENAI_TEXT_MODELS = (("GPT-6 Luna", "gpt-6-luna"), ("GPT-6.2 Sol", "gpt-6.2-sol"),
                      ("GPT-6.3 Astra", "gpt-6.3-astra"))
DEFAULT_OPENAI_MODEL = OPENAI_TEXT_MODELS[0][1]


TEXT_TASKS = {
    "daily": "日常翻译与精读", "word": "单词查询与补义", "bulk": "全文翻译",
    "lesson": "课程讲解", "notes": "学习笔记", "proofread": "文章校对", "writing": "写作判定",
}
REALTIME_MODELS = ("gpt-realtime-2.1-mini", "gpt-realtime-2.1")
OPENAI_VOICES = ("marin", "cedar", "alloy", "coral", "sage", "verse")
ASSESS_MODEL = "gpt-6.3-astra"


def recommended_model(task: str) -> str:
    return DEFAULT_OPENAI_MODEL if task in ("daily", "word") else "gpt-6.2-sol"


@dataclass(slots=True)
class AppSettings:
    section_target_characters: int = 500
    case_sensitive: bool = True
    show_live_stats: bool = True
    target_wpm: int = 60
    target_accuracy: float = 98.0
    theme: str = "light"
    font_size: int = 18
    sentence_learning_enabled: bool = True
    show_translation_after_sentence: bool = True
    idle_pause_seconds: int = 3
    translation_auto_on_demand: bool = True
    translation_provider: str = "deepseek"
    translation_model: str = "deepseek-v4-flash"
    openai_model: str = DEFAULT_OPENAI_MODEL
    text_routes: dict[str, list[str]] = field(default_factory=dict)
    previous_ai: dict = field(default_factory=dict)
    openai_tts_model: str = REALTIME_MODELS[0]
    openai_voice: str = OPENAI_VOICES[0]
    speaking_provider: str = "off"
    auto_assess: bool = False
    translation_prompt_version: str = "sentence-v1"
    tts_provider: str = "minimax"
    tts_model: str = "speech-2.8-hd"
    tts_voice_id: str = "English_expressive_narrator"
    tts_speed: float = 1.0
    vocabulary_typing_count: int = 5
    vocabulary_auto_enrich: bool = True
    vocabulary_audio_preference: str = "dictionary"
    daily_learning_goal_minutes: int = DEFAULT_DAILY_GOAL_MINUTES
    learning_idle_timeout_seconds: int = 90
    checkin_animation_enabled: bool = True
    health_reminders_enabled: bool = True
    reduce_motion: bool = False
    fsrs_desired_retention: float = 0.90
    fsrs_new_cards_per_day: int = 20
    fsrs_review_soft_limit: int = 100
    review_auto_gloss: bool = False

    def route(self, task: str) -> tuple[str, str]:
        choice = self.text_routes.get(task)
        if isinstance(choice, list) and len(choice) == 2 and all(isinstance(x, str) for x in choice):
            return choice[0], choice[1]
        return self.translation_provider, self.active_text_model

    @property
    def active_text_model(self) -> str:
        # translation_model is the original DeepSeek preference. Keep it across switches.
        return self.openai_model if self.translation_provider == "openai" else self.translation_model
