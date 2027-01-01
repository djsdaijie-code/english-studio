from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from english_typing_trainer.services.lexicon import lemma

from english_typing_trainer.database.manager import DatabaseManager
from english_typing_trainer.database.repositories import PracticeRepository
from english_typing_trainer.typing_engine.text_analysis import humanize_character

ERROR_TYPE_LABELS = {
    "wrong_character": "字符错误",
    "case_error": "大小写错误",
    "space_error": "空格错误",
    "newline_error": "换行错误",
    "punctuation_error": "标点错误",
}


@dataclass(frozen=True)
class StudySummary:
    first: date
    days: int
    seconds: dict[date, float]
    checkins: int
    task_days: int
    lessons: int
    words: int
    accuracy: float | None


class StatisticsService:
    def __init__(self, database: DatabaseManager) -> None:
        self._database = database
        self._repository = PracticeRepository(database.connect)

    def study_summary(self, period, study, review_state) -> StudySummary:
        from english_typing_trainer.database.sense_reviews import prepare_senses
        today = study.today()
        end = today + timedelta(days=1)
        db = self._database.connect()
        prepare_senses(db)
        zone = study.fsrs.local_timezone
        if period == "week":
            first = today - timedelta(days=today.weekday())
            days = 7
        elif period == "month":
            first = today.replace(day=1)
            days = monthrange(today.year, today.month)[1]
        elif period == "all":
            earliest = db.execute("""
                SELECT min(day) FROM (
                    SELECT min(date) AS day FROM daily_learning_stats
                    UNION ALL SELECT min(substr(created_at,1,10)) FROM practice_sessions
                    UNION ALL SELECT min(substr(occurred_at,1,10)) FROM learning_events
                )
            """).fetchone()[0]
            first = min(today, date.fromisoformat(earliest)) if earliest else today
            oldest = db.execute("SELECT min(reviewed_at_utc) FROM all_word_logs").fetchone()[0]
            if oldest:
                first = min(first, datetime.fromisoformat(oldest).astimezone(zone).date())
            days = (today - first).days + 1
        else:
            raise ValueError(period)

        bounds = (first.isoformat(), end.isoformat())
        daily = db.execute("""
            SELECT date, effective_seconds, checked_in FROM daily_learning_stats
            WHERE date >= ? AND date < ?
        """, bounds).fetchall()
        seconds = {date.fromisoformat(key): value for key, value, _ in daily}
        checkins = sum(flag for _, _, flag in daily)
        scores, measured = self._repository.accuracy_totals(first, end)
        lessons = 0
        lesson_days = set()
        # A lesson has its own result and is never persisted as a practice session.
        for day, score in db.execute("""
            SELECT substr(occurred_at,1,10),
                   CASE WHEN json_valid(metadata_json) THEN json_extract(metadata_json, '$.accuracy') END
            FROM learning_events WHERE event_type='course_lesson_completed'
                AND occurred_at >= ? AND occurred_at < ?
        """, bounds):
            lessons += 1
            lesson_days.add(day)
            if isinstance(score, (float, int)) and 0 <= score <= 100:
                scores += score
                measured += 1
        completed = {day for day, in db.execute("""
            SELECT day FROM study_review_days WHERE completed=1 AND day >= ? AND day < ?
        """, bounds)}
        if review_state.done:
            completed.add(today.isoformat())
        else:
            completed.discard(today.isoformat())

        utc = tuple(datetime.combine(d, time.min, zone).astimezone(timezone.utc).isoformat(timespec="seconds")
                    for d in (first, end))
        words = {lemma(word) for word, in db.execute("""
            SELECT DISTINCT e.normalized_word FROM all_word_logs l
            JOIN all_word_cards c ON c.id=l.vocabulary_review_card_id
            JOIN vocabulary_entries e ON e.id=c.vocabulary_entry_id
            WHERE l.reviewed_at_utc >= ? AND l.reviewed_at_utc < ?
              AND c.card_type IN ('meaning', 'spelling')
        """, utc)}
        return StudySummary(first, days, seconds, checkins, len(completed & lesson_days),
                            lessons, len(words), scores / measured if measured else None)

    def overview(self) -> dict[str, object]:
        return self._repository.aggregate_overview(date.today())

    def trend_data(self, range_key: str) -> list[dict[str, object]]:
        days = {"7d": 7, "30d": 30, "90d": 90}.get(range_key)
        rows = self._repository.trend_series(days)
        mapped = {
            row["practice_date"]: {
                "date": row["practice_date"],
                "average_wpm": row["average_wpm"] or 0.0,
                "average_accuracy": row["average_accuracy"] or 0.0,
                "active_minutes": row["active_minutes"] or 0.0,
            }
            for row in rows
        }
        if days is None:
            return list(mapped.values())

        start = date.today() - timedelta(days=days - 1)
        results: list[dict[str, object]] = []
        for offset in range(days):
            current = start + timedelta(days=offset)
            key = current.isoformat()
            results.append(
                mapped.get(
                    key,
                    {
                        "date": key,
                        "average_wpm": 0.0,
                        "average_accuracy": 0.0,
                        "active_minutes": 0.0,
                    },
                )
            )
        return results

    def trend_data_by_group(self, range_key: str, practice_group: str) -> list[dict[str, object]]:
        days = {"7d": 7, "30d": 30, "90d": 90}.get(range_key)
        rows = self._repository.trend_series(days, practice_group=practice_group)
        return [
            {
                "date": row["practice_date"],
                "average_wpm": row["average_wpm"] or 0.0,
                "average_accuracy": row["average_accuracy"] or 0.0,
                "active_minutes": row["active_minutes"] or 0.0,
            }
            for row in rows
        ]

    def error_analysis(self, range_key: str) -> dict[str, list[dict[str, object]]]:
        days = {"7d": 7, "30d": 30}.get(range_key)
        data = self._repository.error_analysis(days)
        types_total = sum(row["error_count"] for row in data["types"]) or 1
        return {
            "characters": [
                {
                    "expected_character": humanize_character(row["expected_character"]),
                    "error_count": row["error_count"],
                }
                for row in data["characters"]
            ],
            "combinations": [
                {
                    "expected_character": humanize_character(row["expected_character"]),
                    "actual_character": humanize_character(row["actual_character"]),
                    "error_count": row["error_count"],
                }
                for row in data["combinations"]
            ],
            "words": [
                {
                    "target_word": row["target_word"],
                    "error_count": row["error_count"],
                }
                for row in data["words"]
            ],
            "types": [
                {
                    "error_type": ERROR_TYPE_LABELS.get(row["error_type"], row["error_type"]),
                    "error_count": row["error_count"],
                    "percentage": (row["error_count"] / types_total) * 100,
                }
                for row in data["types"]
            ],
        }

    def wrong_word_trend(self, days: int = 30) -> list[dict[str, object]]:
        rows = self._repository.recent_wrong_word_series(days)
        mapped = {row["error_date"]: int(row["error_count"]) for row in rows}
        start = date.today() - timedelta(days=days - 1)
        return [
            {
                "date": (start + timedelta(days=offset)).isoformat(),
                "error_count": mapped.get((start + timedelta(days=offset)).isoformat(), 0),
            }
            for offset in range(days)
        ]
