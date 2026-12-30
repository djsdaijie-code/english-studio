"""Whole-lesson passes, independent of item attempts, daily events and check-ins."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
import json

from english_typing_trainer.statistics.metrics import calculate_accuracy


@dataclass(frozen=True)
class LessonStats:
    count: int = 0
    first: str = ""
    last: str = ""
    active_seconds: float = 0
    accuracy_sum: float = 0
    measured: int = 0
    mastered: bool = False
    # None means assigned but not yet typed in this round.
    pending: dict[str, list | None] = field(default_factory=dict)

    @property
    def average(self):
        return self.accuracy_sum / self.measured if self.measured else None


@dataclass(frozen=True)
class LessonRun:
    course: str
    lesson: str
    baseline: LessonStats
    items: frozenset[str]
    required: frozenset[str]


def _date(value):
    return datetime.fromisoformat(value).astimezone().date().isoformat() if value else ""


class LessonHistory:
    def __init__(self, database):
        self.database = database

    def _connection(self):
        conn = self.database.connect()
        conn.execute("""CREATE TABLE IF NOT EXISTS course_lesson_study (
            course_key TEXT NOT NULL REFERENCES course_enrollments(course_stable_key) ON DELETE CASCADE,
            lesson_key TEXT NOT NULL, passes INTEGER NOT NULL, first_day TEXT NOT NULL,
            last_day TEXT NOT NULL, active_seconds REAL NOT NULL, accuracy_sum REAL NOT NULL,
            measured INTEGER NOT NULL, mastered INTEGER NOT NULL, pending TEXT NOT NULL,
            PRIMARY KEY(course_key,lesson_key))""")
        return conn

    @staticmethod
    def _read(row):
        return LessonStats(row["passes"], row["first_day"], row["last_day"], row["active_seconds"],
                           row["accuracy_sum"], row["measured"], bool(row["mastered"]), json.loads(row["pending"]))

    def last_lesson(self, course):
        """Use real typing activity, not the enrollment's next recommended lesson."""
        db = self._connection()
        # A shared sentence may be practiced in a different lesson from its source.
        row = db.execute("""
            SELECT json_extract(metadata_json, '$.lesson')
            FROM learning_events WHERE event_type='course_typing_activity'
              AND json_valid(metadata_json) AND json_extract(metadata_json, '$.course')=?
            ORDER BY occurred_at DESC, id DESC LIMIT 1
        """, (course.stable_key,)).fetchone()
        if not row:
            row = db.execute("""
                SELECT lesson_stable_key FROM course_item_progress
                WHERE course_stable_key=? AND status IN ('in_progress', 'completed')
                ORDER BY last_studied_at DESC, id DESC LIMIT 1
            """, (course.stable_key,)).fetchone()
        if row:
            return next((lesson.lesson_id for level in course.levels for unit in level.units
                         for lesson in unit.lessons if lesson.stable_key == row[0]), None)
        return None

    def summaries(self, course, states, *, initialize=False):
        db = self._connection()
        by_key = {r["lesson_key"]: self._read(r) for r in db.execute(
            "SELECT * FROM course_lesson_study WHERE course_key=?", (course.stable_key,))}
        missing = [lesson for level in course.levels for unit in level.units for lesson in unit.lessons
                   if lesson.stable_key not in by_key]
        if not missing:
            return by_key
        # Legacy item rows point to the original lesson. A review-only day
        # sharing those items can appear complete without ever being opened.
        dates = {key: (_date(first), _date(last)) for key, first, last in db.execute("""
            SELECT lesson_stable_key, min(first_started_at), max(last_studied_at)
            FROM course_item_progress WHERE course_stable_key=? GROUP BY lesson_stable_key
        """, (course.stable_key,))}
        for lesson in missing:
            key = lesson.stable_key
            first, last = dates.get(key, ("", ""))
            completed = key in dates and states.get(lesson.lesson_id) == "completed"
            by_key[key] = LessonStats(int(completed), first, last)
        # Freeze the legacy evidence before a new session can change shared
        # item statuses. Never overwrite a concurrently saved pass or flag.
        if initialize and db.execute("SELECT 1 FROM course_enrollments WHERE course_stable_key=?",
                                     (course.stable_key,)).fetchone():
            with self.database.transaction() as conn:
                conn.executemany("""INSERT OR IGNORE INTO course_lesson_study
                    (course_key,lesson_key,passes,first_day,last_day,active_seconds,accuracy_sum,measured,mastered,pending)
                    VALUES (?,?,?,?,?,0,0,0,0,'{}')""", [
                    (course.stable_key, lesson.stable_key, by_key[lesson.stable_key].count,
                     by_key[lesson.stable_key].first, by_key[lesson.stable_key].last)
                    for lesson in missing])
        return by_key

    @staticmethod
    def _lookup(db, course, lesson, baseline):
        row = db.execute("SELECT * FROM course_lesson_study WHERE course_key=? AND lesson_key=?",
                         (course, lesson)).fetchone()
        return LessonHistory._read(row) if row else baseline

    @staticmethod
    def _write(db, course, lesson, stats):
        db.execute("""INSERT INTO course_lesson_study
            (course_key,lesson_key,passes,first_day,last_day,active_seconds,accuracy_sum,measured,mastered,pending)
            VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(course_key,lesson_key) DO UPDATE SET
            passes=excluded.passes,first_day=excluded.first_day,last_day=excluded.last_day,
            active_seconds=excluded.active_seconds,accuracy_sum=excluded.accuracy_sum,
            measured=excluded.measured,mastered=excluded.mastered,pending=excluded.pending""",
            (course, lesson, stats.count, stats.first, stats.last, stats.active_seconds,
             stats.accuracy_sum, stats.measured, int(stats.mastered), json.dumps(stats.pending)))

    def set_mastered(self, course, lesson, baseline, enabled):
        self._connection()
        with self.database.transaction() as db:
            current = self._lookup(db, course, lesson, baseline)
            if not current.count:
                raise ValueError("请先完整学完本课")
            updated = replace(current, mastered=enabled)
            self._write(db, course, lesson, updated)
            return updated

    def record(self, db, run, key, attempt, snapshot, now):
        """Called inside the same transaction as the successful item save."""
        if not attempt.completed or key not in run.required or not snapshot.is_complete:
            return
        stats = self._lookup(db, run.course, run.lesson, run.baseline)
        # The round's starting count is its generation. Late signals from a
        # completed run, and duplicate signals within one run, are harmless.
        if stats.count != run.baseline.count or stats.pending.get(key) is not None:
            return
        pending = {k: stats.pending.get(k) for k in run.required}
        pending[key] = [attempt.active_seconds, snapshot.correct_keystrokes, snapshot.total_keystrokes]
        today = now.astimezone().date().isoformat()
        first = stats.first or (attempt.started_at or now).astimezone().date().isoformat()
        stats = replace(stats, first=first, last=today, pending=pending)
        if all(value is not None for value in pending.values()):
            # A pre-upgrade interruption can be finished, but the earlier
            # part has no trustworthy timing or score. Omit that whole sample.
            stats = replace(stats, count=stats.count + 1, pending={})
            if run.items.issubset(pending):
                seconds, correct, total = (sum(values) for values in zip(*pending.values()))
                stats = replace(stats, measured=stats.measured + 1,
                                active_seconds=stats.active_seconds + seconds,
                                accuracy_sum=stats.accuracy_sum + calculate_accuracy(correct, total))
        self._write(db, run.course, run.lesson, stats)
