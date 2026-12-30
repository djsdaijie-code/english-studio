from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto
from time import monotonic

from english_typing_trainer.statistics.metrics import (
    calculate_accuracy,
    calculate_cpm,
    calculate_wpm,
)
from english_typing_trainer.typing_engine.text_analysis import classify_error, extract_target_word
from english_typing_trainer.typing_engine.language import is_cjk_character


@dataclass(slots=True)
class TypingErrorRecord:
    target_char: str
    actual_char: str
    position: int
    word: str
    error_type: str
    timestamp: datetime


@dataclass(slots=True)
class TypedCharacterRecord:
    target_char: str
    actual_char: str
    position: int
    is_correct: bool


@dataclass(slots=True)
class SessionSnapshot:
    position: int
    total_keystrokes: int
    correct_keystrokes: int
    error_keystrokes: int
    correct_characters: int
    speed_characters: int
    current_streak: int
    best_streak: int
    elapsed_active_seconds: float
    paused_seconds: float
    wpm: float
    cpm: float
    accuracy: float
    is_complete: bool
    last_error: TypingErrorRecord | None


class _ClockState(Enum):
    STOPPED = auto()
    TYPING = auto()
    WAITING = auto()
    MANUAL = auto()


class TypingSession:
    def __init__(
        self,
        content: str,
        *,
        case_sensitive: bool = True,
        start_position: int = 0,
        speed_mode: str = "english",
        idle_pause_seconds: int = 0,
    ) -> None:
        self.content = content
        self.case_sensitive = case_sensitive
        self.speed_mode = speed_mode if speed_mode in {"english", "chinese"} else "english"
        self.idle_pause_seconds = max(0, idle_pause_seconds)
        self.start_position = max(0, min(start_position, len(content)))
        self.position = self.start_position
        self.total_keystrokes = 0
        self.correct_keystrokes = 0
        self.error_keystrokes = 0
        self.correct_characters = 0
        self._correct_hanzi = 0
        self.current_streak = 0
        self.best_streak = 0
        self.started_at: datetime | None = None
        self.completed_at: datetime | None = None
        self._clock_state = _ClockState.STOPPED
        self._interval_start = 0.0
        self._active_seconds_accumulator = 0.0
        self._idle_seconds = 0.0
        self._manual_seconds = 0.0
        self.timing_breakdown: dict[str, float] = {}
        self._persisted = False
        self._persisted_session_id: int | None = None
        self.errors: list[TypingErrorRecord] = []
        self.typed_characters: list[TypedCharacterRecord] = []
        self.last_error: TypingErrorRecord | None = None

    @property
    def is_complete(self) -> bool:
        return self.position >= len(self.content)

    @property
    def is_paused(self) -> bool:
        return self._clock_state == _ClockState.MANUAL

    @property
    def waiting_for_input(self) -> bool:
        """Idle and focus pauses accept typing without a manual resume."""
        self._check_idle_at(monotonic())
        return self._clock_state == _ClockState.WAITING

    @property
    def is_persisted(self) -> bool:
        return self._persisted

    @property
    def persisted_session_id(self) -> int | None:
        return self._persisted_session_id

    @property
    def elapsed_active_seconds(self) -> float:
        return self._timing_at(monotonic())[0]

    @property
    def paused_seconds(self) -> float:
        _, idle, manual = self._timing_at(monotonic())
        return idle + manual

    def _check_idle_at(self, now: float) -> None:
        # Each accepted edit starts a typing interval. Even if the UI timer is
        # delayed, only the configured interval after the edit counts as active.
        if self._clock_state != _ClockState.TYPING or not self.idle_pause_seconds:
            return
        deadline = self._interval_start + self.idle_pause_seconds
        if now >= deadline:
            self._active_seconds_accumulator += self.idle_pause_seconds
            self._interval_start = deadline
            self._clock_state = _ClockState.WAITING

    def _timing_at(self, now: float) -> tuple[float, float, float]:
        self._check_idle_at(now)
        active, idle, manual = self._active_seconds_accumulator, self._idle_seconds, self._manual_seconds
        interval = max(0.0, now - self._interval_start)
        if self._clock_state == _ClockState.TYPING:
            active += interval
        elif self._clock_state == _ClockState.WAITING:
            idle += interval
        elif self._clock_state == _ClockState.MANUAL:
            manual += interval
        return active, idle, manual

    def _start_interval(self, state: _ClockState) -> None:
        now = monotonic()
        self._active_seconds_accumulator, self._idle_seconds, self._manual_seconds = self._timing_at(now)
        self._interval_start = now
        self._clock_state = state

    def hold_for_dialog(self) -> float | None:
        now = monotonic()
        self._check_idle_at(now)
        if self._clock_state != _ClockState.TYPING:
            return None
        age = now - self._interval_start
        self.pause()
        return age

    def resume_after_dialog(self, age: float | None) -> None:
        if age is not None and self.is_paused:
            self._start_interval(_ClockState.TYPING)
            # Keep the portion of the idle allowance used before opening the dialog.
            self._active_seconds_accumulator -= age
            self._interval_start -= age

    def suspend_input(self) -> None:
        if self._clock_state == _ClockState.TYPING:
            self._start_interval(_ClockState.WAITING)

    def pause(self) -> None:
        if self._clock_state in {_ClockState.TYPING, _ClockState.WAITING}:
            self._start_interval(_ClockState.MANUAL)

    def resume(self) -> None:
        if self.is_paused:
            self._start_interval(_ClockState.WAITING)

    def handle_character(self, actual_char: str) -> bool:
        if self.is_complete or self.is_paused or len(actual_char) != 1:
            return False

        if self.started_at is None:
            self.started_at = datetime.now()
        self._start_interval(_ClockState.TYPING)

        character_position = self.position
        expected_char = self.content[character_position]
        is_correct = self._matches(actual_char, expected_char)
        self.total_keystrokes += 1

        if is_correct:
            self.correct_keystrokes += 1
            self.correct_characters += 1
            if self.speed_mode == "chinese" and is_cjk_character(expected_char):
                self._correct_hanzi += 1
            self.current_streak += 1
            self.best_streak = max(self.best_streak, self.current_streak)
            self.last_error = None
        else:
            self.error_keystrokes += 1
            self.current_streak = 0
            error_record = TypingErrorRecord(
                target_char=expected_char,
                actual_char=actual_char,
                position=character_position,
                word=extract_target_word(self.content, character_position),
                error_type=classify_error(expected_char, actual_char),
                timestamp=datetime.now(),
            )
            self.errors.append(error_record)
            self.last_error = error_record

        self.typed_characters.append(
            TypedCharacterRecord(
                target_char=expected_char,
                actual_char=actual_char,
                position=character_position,
                is_correct=is_correct,
            )
        )
        self.position += 1
        if self.is_complete:
            self._finish()
        return is_correct

    def handle_backspace(self) -> bool:
        if self.is_paused or self.completed_at is not None or not self.typed_characters:
            return False
        last_typed = self.typed_characters[-1]
        if last_typed.position < self.start_position or last_typed.position != self.position - 1:
            return False
        self._start_interval(_ClockState.TYPING)
        self.typed_characters.pop()
        self.position -= 1
        self.current_streak = 0
        # Speed counts retained characters. Accuracy still includes all attempts.
        if last_typed.is_correct:
            self.correct_characters -= 1
            if self.speed_mode == "chinese" and is_cjk_character(last_typed.target_char):
                self._correct_hanzi -= 1
        return True

    def skip_whitespace_to(self, position: int) -> None:
        target = max(self.position, min(position, len(self.content)))
        if any(not character.isspace() for character in self.content[self.position:target]):
            raise ValueError("只能跳过尚未输入的空白字符。")
        self.position = target
        if self.is_complete and self.started_at is not None:
            self._finish()

    def mark_persisted(self, session_id: int) -> None:
        self._persisted = True
        self._persisted_session_id = session_id

    def _matches(self, actual_char: str, expected_char: str) -> bool:
        if self.case_sensitive:
            return actual_char == expected_char
        return actual_char.casefold() == expected_char.casefold()

    def snapshot(self) -> SessionSnapshot:
        speed_characters = self._correct_hanzi if self.speed_mode == "chinese" else self.correct_characters
        elapsed, idle, manual = self._timing_at(monotonic())
        if idle or manual:
            self.timing_breakdown = {
                "total_elapsed_seconds": elapsed + idle + manual,
                "idle_seconds": idle,
                "manual_paused_seconds": manual,
            }
        return SessionSnapshot(
            position=self.position,
            total_keystrokes=self.total_keystrokes,
            correct_keystrokes=self.correct_keystrokes,
            error_keystrokes=self.error_keystrokes,
            correct_characters=self.correct_characters,
            speed_characters=speed_characters,
            current_streak=self.current_streak,
            best_streak=self.best_streak,
            elapsed_active_seconds=elapsed,
            paused_seconds=idle + manual,
            wpm=(
                0.0
                if self.speed_mode == "chinese"
                else calculate_wpm(self.correct_characters, elapsed)
            ),
            cpm=calculate_cpm(speed_characters, elapsed),
            accuracy=calculate_accuracy(self.correct_keystrokes, self.total_keystrokes),
            is_complete=self.is_complete,
            last_error=self.last_error,
        )

    def _finish(self) -> None:
        if self.completed_at is not None:
            return
        self._start_interval(_ClockState.STOPPED)
        self.completed_at = datetime.now()
