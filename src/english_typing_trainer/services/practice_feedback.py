"""Local comparisons of runs measured with the same active-input clock."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from hashlib import sha256
import json
import math
import re

from english_typing_trainer.database.manager import DatabaseManager
from english_typing_trainer.database.repositories import SettingsRepository
from english_typing_trainer.models.practice import PracticeMaterial
from english_typing_trainer.models.sentence import ArticleSentence
from english_typing_trainer.services.sentence_segmentation import SentenceSegmentationService
from english_typing_trainer.statistics.metrics import has_sufficient_speed_data
from english_typing_trainer.typing_engine.session import SessionSnapshot, TypingSession


@dataclass(frozen=True, slots=True)
class ResultChange:
    speed: float
    accuracy_points: float


def mistaken_sentences(
    session: TypingSession, sentences: Sequence[ArticleSentence] | None = None,
    *, retry_lines: Sequence[str] | None = None,
) -> list[str]:
    """Map mistakes, including corrected ones, to the original sentence boundaries."""
    if not session.errors:
        return []
    text = session.content
    if retry_lines:
        pieces = []
        position = 0
        for line in retry_lines:
            pieces.append((position, line))
            position += len(line) + 1
    elif sentences:
        # Article offsets are absolute. Course sentences may have no separating whitespace.
        base = sentences[0].start_offset - (len(text) - len(text.lstrip()))
        pieces = [(s.start_offset - base, s.text) for s in sentences]
    else:
        pieces = []
        splitter = SentenceSegmentationService(max_sentence_characters=len(text) + 1)
        for segment in splitter.split(text):
            start = 0
            for end in re.finditer(r"[。！？]+[”’」』）】]*", segment.text):
                pieces.append((segment.start_offset + start, segment.text[start:end.end()]))
                start = end.end()
            if segment.text[start:].strip():
                pieces.append((segment.start_offset + start, segment.text[start:]))
    starts = [offset for offset, _ in pieces]
    # A mistyped separator belongs to the preceding sentence, or the first for leading space.
    indices = {max(0, bisect_right(starts, error.position) - 1) for error in session.errors}
    return list(dict.fromkeys(
        part.strip() for index, (_, part) in enumerate(pieces) if index in indices and part.strip()
    ))


def _digest(value) -> str:
    return sha256(json.dumps(value, ensure_ascii=False).encode("utf-8")).hexdigest()


def record_result(
    database: DatabaseManager,
    material: PracticeMaterial,
    session: TypingSession,
    snapshot: SessionSnapshot,
    *,
    course: tuple[str, str] | None,
    sentences: Sequence[ArticleSentence] | None,
    idle_seconds: int,
    retry_source: PracticeMaterial | None = None,
) -> ResultChange | None:
    """Keep only the last result per source. Never infer old timing rules from history."""
    if not snapshot.is_complete or not session.is_complete:
        return None
    origin = retry_source or material
    source = (material.practice_type, origin.practice_type, origin.article_id, origin.section_id,
              origin.practice_set_id, course)
    key = "practice_feedback_v2." + _digest(source)
    # Sentence boundaries affect which spaces are typed and when the clock stops.
    boundaries = [(s.start_offset, s.end_offset) for s in sentences] if sentences is not None else None
    signature = _digest((session.content, session.speed_mode, session.case_sensitive, boundaries, idle_seconds))
    speed = snapshot.cpm if session.speed_mode == "chinese" else snapshot.wpm
    comparable = not (session.start_position or material.resume_character_index) and has_sufficient_speed_data(
        correct_characters=snapshot.speed_characters, active_seconds=snapshot.elapsed_active_seconds,
    )
    # A partial/very short finish invalidates the last comparison for this source.
    current = (
        dict(signature=signature, speed=speed, accuracy=snapshot.accuracy, session_id=session.persisted_session_id)
        if comparable else {}
    )
    settings = SettingsRepository(database.connect)
    with database.transaction() as connection:
        previous = settings.get(key)
        settings.set_many(connection, {key: json.dumps(current)})
        if not comparable or not previous:
            return None
        try:
            prior = json.loads(previous)
            if not isinstance(prior, dict) or prior.get("signature") != signature:
                return None
            old_id = prior["session_id"]
            if old_id is not None:
                if not isinstance(old_id, int) or old_id == session.persisted_session_id:
                    return None
                if not connection.execute("SELECT 1 FROM practice_sessions WHERE id=?", (old_id,)).fetchone():
                    return None
            last_speed, last_accuracy = float(prior["speed"]), float(prior["accuracy"])
            if not math.isfinite(last_speed) or last_speed < 0 or not 0 <= last_accuracy <= 100:
                return None
        except (ValueError, TypeError, KeyError, OverflowError):
            return None
    return ResultChange(speed - last_speed, snapshot.accuracy - last_accuracy)
