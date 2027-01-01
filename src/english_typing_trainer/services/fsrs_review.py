from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta, timezone, tzinfo

from fsrs import Card, Rating, Scheduler

from english_typing_trainer.database.fsrs_review_repository import FsrsReviewRepository
from english_typing_trainer.database.manager import DatabaseManager
from english_typing_trainer.database.sense_reviews import prepare_senses
from english_typing_trainer.models.fsrs_review import FsrsProfile, ReviewQueue, ReviewQueueItem, VocabularyReviewCard, VocabularyReviewLog
from english_typing_trainer.models.vocabulary import VocabularyContext


RATINGS = {"again": Rating.Again, "hard": Rating.Hard, "good": Rating.Good, "easy": Rating.Easy}
RATING_LABELS = {"again": "忘记了", "hard": "困难", "good": "记得", "easy": "很熟"}


@dataclass(slots=True)
class _QueuePlan:
    card_ids: list[int]
    new_entries: list[tuple[int, int | None, datetime]]
    size: int
    new_count: int


class FsrsReviewService:
    """Keeps all FSRS state in UTC while allowing deterministic clocks in tests."""

    def __init__(self, database: DatabaseManager, *, now_provider=None, local_timezone: tzinfo | None = None) -> None:
        self.database = database
        self.course_repository = None
        self.repository = FsrsReviewRepository(database.connect)
        self._now_provider = now_provider or (lambda: datetime.now(timezone.utc))
        # None lets the OS resolve local offsets at each midnight, including DST changes.
        self.local_timezone = local_timezone
        self._context_resolver: Callable[[VocabularyContext], str] | None = None

    def set_context_resolver(
        self, resolver: Callable[[VocabularyContext], str] | None
    ) -> None:
        self._context_resolver = resolver

    def now(self) -> datetime:
        value = self._now_provider()
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)

    def profile(self) -> FsrsProfile:
        current = self.repository.get_profile()
        if current is not None:
            return current
        now = self.now()
        scheduler = Scheduler(desired_retention=0.90, enable_fuzzing=True)
        profile = FsrsProfile(scheduler.to_json(), 0.90)
        with self.database.transaction() as connection:
            self.repository.save_profile(connection, profile, now)
        return profile

    def set_desired_retention(self, value: float) -> FsrsProfile:
        if value not in {0.85, 0.90, 0.93}:
            raise ValueError("期望记忆保持率仅支持 85%、90% 或 93%。")
        profile = self.profile()
        scheduler = Scheduler(desired_retention=value, enable_fuzzing=True)
        profile.scheduler_json = scheduler.to_json()
        profile.desired_retention = value
        with self.database.transaction() as connection:
            self.repository.save_profile(connection, profile, self.now())
        return profile

    def preview_today_count(self, *, new_limit: int = 20, soft_limit: int = 100) -> int:
        """Count cards available this round without creating cards or loading dictionary data."""
        return self._plan_today_queue(self.now(), new_limit, soft_limit).size

    def _plan_today_queue(self, now: datetime, new_limit: int, soft_limit: int, scope=None) -> _QueuePlan:
        if soft_limit <= 0:
            return _QueuePlan([], [], 0, 0)
        day_start, day_end = self._utc_day_bounds(now)
        used = self.repository.count_reviewed_new_for_day(day_start, day_end)
        remaining = max(0, new_limit - used)
        card_ids = []
        started_count = 0
        # Unrated cards may already exist after opening a queue or collecting a course word.
        # They share the same new-word quota as words without any cards.
        selected_words: set[int] = set()
        # In a filtered round, apply the limit after matching the selected book.
        limit = -1 if scope is not None else soft_limit
        for card_id, entry_id, started in self.repository.list_due_candidates(now, limit):
            if len(card_ids) >= soft_limit:
                break
            if scope is not None and entry_id not in scope:
                continue
            if started:
                started_count += 1
            elif entry_id not in selected_words:
                if not remaining:
                    break
                selected_words.add(entry_id)
                remaining -= 1
            card_ids.append(card_id)

        new_entries = []
        size = len(card_ids)
        if remaining and size < soft_limit:
            for entry_id, context_id, legacy_due in self.repository.iter_new_entries():
                if scope is not None and entry_id not in scope:
                    continue
                due = self._legacy_due(legacy_due, now)
                if due > now:
                    continue
                new_entries.append((entry_id, context_id, due))
                size = min(soft_limit, size + 2)
                remaining -= 1
                if not remaining or size == soft_limit:
                    break
        return _QueuePlan(card_ids, new_entries, size, size - started_count)

    def build_today_queue(self, *, new_limit: int = 20, soft_limit: int = 100,
                          scope: dict[int, int] | None = None) -> ReviewQueue:
        """Optionally restrict to entry IDs and show the selected book's context for this round."""
        now = self.now()
        plan = self._plan_today_queue(now, new_limit, soft_limit, scope)
        if plan.new_entries:
            with self.database.transaction() as connection:
                for entry_id, context_id, initial_due in plan.new_entries:
                    for card_type in ("spelling", "meaning"):
                        card = self._initial_card(entry_id, context_id, card_type, initial_due)
                        self.repository.create_card(connection, card, now)
                        assert card.id is not None
                        plan.card_ids.append(card.id)
        overdue, due, learning = self.repository.count_due(now)
        items = self.load_items(plan.card_ids[:plan.size], scope)
        return ReviewQueue(items, overdue, due, learning, plan.new_count)

    def load_items(self, card_ids, scope=None):
        rows = self.repository.load_cards(card_ids)
        items = []
        preferred = {}
        for card, entry, context in rows:
            if scope is not None and scope.get(entry.id):
                if entry.id not in preferred:
                    _, contexts, _ = self._entry_detail(entry.id)
                    preferred[entry.id] = next((c for c in contexts if c.id == scope[entry.id]), None)
                context = preferred[entry.id]
            items.append(ReviewQueueItem(card, entry, self._resolve_context(context)))
        return items

    def rate(self, card_id: int, rating: str, *, before_record=None) -> VocabularyReviewCard:
        if rating not in RATINGS:
            raise ValueError("未知的 FSRS 评分。")
        stored = self.repository.get_card(card_id)
        if stored is None:
            raise ValueError("复习卡不存在。")
        now = self.now()
        profile = self.profile()
        scheduler = Scheduler.from_json(profile.scheduler_json)
        previous_json = stored.fsrs_card_json
        card = Card.from_json(previous_json)
        updated, review_log = scheduler.review_card(card, RATINGS[rating], review_datetime=now)
        stored.fsrs_card_json = updated.to_json()
        stored.due_at_utc = updated.due.astimezone(timezone.utc)
        stored.last_reviewed_at_utc = now
        stored.state = updated.state.name.lower()
        log = VocabularyReviewLog(stored.id or 0, rating, review_log.to_json(), previous_json, now)
        with self.database.transaction() as connection:
            if before_record is not None:
                before_record(connection)
            self.repository.update_card(connection, stored, now)
            self.repository.add_log(connection, log, now)
        return stored

    def defer(self, card_id: int, minutes: int = 10) -> VocabularyReviewCard:
        stored = self.repository.get_card(card_id)
        if stored is None:
            raise ValueError("复习卡不存在。")
        now = self.now()
        card = Card.from_json(stored.fsrs_card_json)
        card.due = now + timedelta(minutes=minutes)
        stored.fsrs_card_json = card.to_json()
        stored.due_at_utc = card.due
        with self.database.transaction() as connection:
            self.repository.update_card(connection, stored, now)
        return stored

    def ensure_entry_cards(
        self, entry_id: int, context_id: int | None = None
    ) -> tuple[VocabularyReviewCard, ...]:
        return tuple(
            item.card
            for item in self._create_initial_cards(
                entry_id, context_id, None, self.now()
            )
        )

    def suspend_entry(self, entry_id: int, suspended: bool = True) -> None:
        now = self.now()
        with self.database.transaction() as connection:
            prepare_senses(connection)
            connection.execute("UPDATE sense_review_cards SET is_suspended=? WHERE vocabulary_entry_id=?",
                               (int(suspended), entry_id))
            for card_type in ("spelling", "meaning"):
                card = self.repository.get_card_for_entry(entry_id, card_type)
                if card is None:
                    continue
                card.is_suspended = suspended
                self.repository.update_card(connection, card, now)

    def _create_initial_cards(self, entry_id: int, context_id: int | None, legacy_due: str | None, now: datetime) -> list[ReviewQueueItem]:
        created: list[ReviewQueueItem] = []
        entry, contexts, _state = self._entry_detail(entry_id)
        if entry is None:
            return created
        context = next((item for item in contexts if item.id == context_id), contexts[0] if contexts else None)
        context = self._resolve_context(context)
        initial_due = self._legacy_due(legacy_due, now)
        with self.database.transaction() as connection:
            for card_type in ("spelling", "meaning"):
                existing = self.repository.get_card_for_entry(entry_id, card_type)
                if existing is not None:
                    created.append(ReviewQueueItem(existing, entry, context))
                    continue
                card = self._initial_card(entry_id, context.id if context else None, card_type, initial_due)
                self.repository.create_card(connection, card, now)
                created.append(ReviewQueueItem(card, entry, context))
        return created

    @staticmethod
    def _initial_card(entry_id: int, context_id: int | None, card_type: str, due: datetime) -> VocabularyReviewCard:
        fsrs_card = Card(due=due)
        return VocabularyReviewCard(
            entry_id, card_type, fsrs_card.to_json(), due, context_id, state=fsrs_card.state.name.lower()
        )

    def _entry_detail(self, entry_id: int):
        from english_typing_trainer.database.vocabulary_learning_repository import VocabularyLearningRepository
        repository = VocabularyLearningRepository(self.database.connect)
        return repository.get_entry(entry_id), repository.list_contexts(entry_id), repository.get_state(entry_id)

    def _legacy_due(self, value: str | None, now: datetime) -> datetime:
        if not value:
            return now
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=self.local_timezone)
            return parsed.astimezone(timezone.utc)
        except ValueError:
            return now

    def _utc_day_bounds(self, now: datetime) -> tuple[datetime, datetime]:
        local_date = now.astimezone(self.local_timezone).date()
        start = datetime.combine(local_date, time.min, self.local_timezone)
        return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)

    def _resolve_context(
        self, context: VocabularyContext | None
    ) -> VocabularyContext | None:
        if (
            context is None
            or context.source_type != "built_in_course"
            or self._context_resolver is None
        ):
            return context
        return replace(context, source_sentence=self._context_resolver(context))
