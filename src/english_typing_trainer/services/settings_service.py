from __future__ import annotations

import json

from english_typing_trainer.database.manager import DatabaseManager
from english_typing_trainer.database.repositories import SettingsRepository
from english_typing_trainer.models.settings import (
    AppSettings, DEFAULT_DAILY_GOAL_MINUTES, DEFAULT_OPENAI_MODEL, OPENAI_VOICES, REALTIME_MODELS,
)


def _mapping(value):
    try:
        items = json.loads(value)
        return items if isinstance(items, dict) else {}
    except (TypeError, ValueError):
        return {}


class SettingsService:
    def __init__(self, database: DatabaseManager) -> None:
        self._database = database
        self._repository = SettingsRepository(database.connect)

    def initialize_daily_goal(self) -> None:
        """Replace the historical schema seed only when creating a new profile."""
        with self._database.transaction() as connection:
            self._repository.set_many(
                connection, {"daily_learning_goal_minutes": str(DEFAULT_DAILY_GOAL_MINUTES)}
            )

    def get_sentence_speed(self) -> float | None:
        value = self._repository.get("sentence_speed")
        return float(value) if value in ("0.8", "1.0", "1.2") else None

    def remember_sentence_speed(self, speed: float) -> None:
        if speed not in (0.8, 1.0, 1.2) or speed == self.get_sentence_speed():
            return
        with self._database.transaction() as connection:
            self._repository.set_many(connection, {"sentence_speed": f"{speed:.1f}"})

    def get_settings(self) -> AppSettings:
        raw_values = self._repository.get_all()
        return AppSettings(
            section_target_characters=int(raw_values.get("section_target_characters", 500)),
            case_sensitive=self._to_bool(raw_values.get("case_sensitive"), True),
            show_live_stats=self._to_bool(raw_values.get("show_live_stats"), True),
            target_wpm=int(raw_values.get("target_wpm", 60)),
            target_accuracy=float(raw_values.get("target_accuracy", 98.0)),
            theme=raw_values.get("theme", "light"),
            font_size=int(raw_values.get("font_size", 18)),
            sentence_learning_enabled=self._to_bool(raw_values.get("sentence_learning_enabled"), True),
            show_translation_after_sentence=self._to_bool(raw_values.get("show_translation_after_sentence"), True),
            idle_pause_seconds=int(raw_values.get("idle_pause_seconds", 3)),
            translation_auto_on_demand=self._to_bool(raw_values.get("translation_auto_on_demand"), True),
            translation_provider=raw_values.get("translation_provider", "deepseek"),
            translation_model=raw_values.get("translation_model", "deepseek-v4-flash"),
            openai_model=raw_values.get("openai_model", DEFAULT_OPENAI_MODEL),
            text_routes=_mapping(raw_values.get("text_routes")),
            previous_ai=_mapping(raw_values.get("previous_ai")),
            openai_tts_model=raw_values.get("openai_tts_model", REALTIME_MODELS[0]),
            openai_voice=raw_values.get("openai_voice", OPENAI_VOICES[0]),
            speaking_provider=raw_values.get("speaking_provider", "off"),
            auto_assess=self._to_bool(raw_values.get("auto_assess"), False),
            translation_prompt_version=raw_values.get("translation_prompt_version", "sentence-v1"),
            tts_provider=raw_values.get("tts_provider", "minimax"),
            tts_model=raw_values.get("tts_model", "speech-2.8-hd"),
            tts_voice_id=raw_values.get("tts_voice_id", "English_expressive_narrator"),
            tts_speed=float(raw_values.get("tts_speed", 1.0)),
            vocabulary_typing_count=int(raw_values.get("vocabulary_typing_count", 5)),
            vocabulary_auto_enrich=self._to_bool(raw_values.get("vocabulary_auto_enrich"), True),
            review_auto_gloss=self._to_bool(raw_values.get("review_auto_gloss"), False),
            vocabulary_audio_preference=raw_values.get("vocabulary_audio_preference", "dictionary"),
            daily_learning_goal_minutes=int(raw_values.get("daily_learning_goal_minutes", DEFAULT_DAILY_GOAL_MINUTES)),
            learning_idle_timeout_seconds=int(raw_values.get("learning_idle_timeout_seconds", 90)),
            checkin_animation_enabled=self._to_bool(raw_values.get("checkin_animation_enabled"), True),
            health_reminders_enabled=self._to_bool(raw_values.get("health_reminders_enabled"), True),
            reduce_motion=self._to_bool(raw_values.get("reduce_motion"), False),
            fsrs_desired_retention=float(raw_values.get("fsrs_desired_retention", 0.90)),
            fsrs_new_cards_per_day=int(raw_values.get("fsrs_new_cards_per_day", 20)),
            fsrs_review_soft_limit=int(raw_values.get("fsrs_review_soft_limit", 100)),
        )

    def save_settings(self, settings: AppSettings) -> AppSettings:
        values = {
            "section_target_characters": str(settings.section_target_characters),
            "case_sensitive": "1" if settings.case_sensitive else "0",
            "show_live_stats": "1" if settings.show_live_stats else "0",
            "target_wpm": str(settings.target_wpm),
            "target_accuracy": str(settings.target_accuracy),
            "theme": settings.theme,
            "font_size": str(settings.font_size),
            "sentence_learning_enabled": "1" if settings.sentence_learning_enabled else "0",
            "show_translation_after_sentence": "1" if settings.show_translation_after_sentence else "0",
            "idle_pause_seconds": str(settings.idle_pause_seconds),
            "translation_auto_on_demand": "1" if settings.translation_auto_on_demand else "0",
            "translation_provider": settings.translation_provider,
            "translation_model": settings.translation_model,
            "openai_model": settings.openai_model,
            "text_routes": json.dumps(settings.text_routes),
            "previous_ai": json.dumps(settings.previous_ai),
            "openai_tts_model": settings.openai_tts_model,
            "openai_voice": settings.openai_voice,
            "speaking_provider": settings.speaking_provider,
            "auto_assess": "1" if settings.auto_assess else "0",
            "translation_prompt_version": settings.translation_prompt_version,
            "tts_provider": settings.tts_provider,
            "tts_model": settings.tts_model,
            "tts_voice_id": settings.tts_voice_id,
            "tts_speed": str(settings.tts_speed),
            "vocabulary_typing_count": str(settings.vocabulary_typing_count),
            "vocabulary_auto_enrich": "1" if settings.vocabulary_auto_enrich else "0",
            "review_auto_gloss": "1" if settings.review_auto_gloss else "0",
            "vocabulary_audio_preference": settings.vocabulary_audio_preference,
            "daily_learning_goal_minutes": str(settings.daily_learning_goal_minutes),
            "learning_idle_timeout_seconds": str(settings.learning_idle_timeout_seconds),
            "checkin_animation_enabled": "1" if settings.checkin_animation_enabled else "0",
            "health_reminders_enabled": "1" if settings.health_reminders_enabled else "0",
            "reduce_motion": "1" if settings.reduce_motion else "0",
            "fsrs_desired_retention": str(settings.fsrs_desired_retention),
            "fsrs_new_cards_per_day": str(settings.fsrs_new_cards_per_day),
            "fsrs_review_soft_limit": str(settings.fsrs_review_soft_limit),
        }
        # An explicit change to the global default also applies to the next lesson.
        if settings.tts_speed != float(self._repository.get("tts_speed") or 1.0):
            values["sentence_speed"] = f"{settings.tts_speed:.1f}"
        with self._database.transaction() as connection:
            self._repository.set_many(connection, values)
        return self.get_settings()

    def _to_bool(self, value: str | None, default: bool) -> bool:
        if value is None:
            return default
        return value in {"1", "true", "True", "yes"}
