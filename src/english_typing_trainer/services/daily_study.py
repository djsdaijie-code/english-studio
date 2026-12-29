"""A local calendar day of tasks, independent of the duration check-in ledger."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import json

from english_typing_trainer.services.fsrs_review import FsrsReviewService


@dataclass(frozen=True)
class ReviewState:
    due: int = 0
    new: int = 0
    rated: int = 0
    deferred: int = 0
    started: bool = False

    @property
    def available(self):
        return self.due + self.new

    @property
    def done(self):
        return not (self.available or self.deferred)

    @property
    def action(self):
        if self.available:
            return "继续复习" if self.started else "开始复习"
        if self.deferred:
            return "稍后复习"
        return "已完成" if self.rated else "无需复习"

    @property
    def detail(self):
        if self.available:
            return f"{self.due} 张待复习   ·   {self.new} 张新卡"
        if self.deferred:
            return f"{self.deferred} 张已推迟，到时可继续"
        return f"今天已复习 {self.rated} 张卡" if self.rated else "今天没有待复习的卡片"


@dataclass(frozen=True)
class _Candidate:
    entry: int
    card_id: int | None
    new: bool
    context: int | None = None
    kind: str = ""


class DailyStudy:
    """Freeze card identities on Start, never on preview. Ratings stay in FSRS."""
    def __init__(self, fsrs: FsrsReviewService):
        self.fsrs = fsrs
        self.db = fsrs.database

    def today(self):
        return self.fsrs.now().astimezone(self.fsrs.local_timezone).date()

    def _ledger(self):
        conn = self.db.connect()
        conn.execute("""CREATE TABLE IF NOT EXISTS study_review_days (
            day TEXT PRIMARY KEY, plan TEXT NOT NULL, completed INTEGER NOT NULL DEFAULT 0
        )""")
        return conn

    def _candidates(self, settings, now, day):
        # Vocabulary timestamps are recorded in local time. FSRS due times are UTC.
        service = self.fsrs
        repo = service.repository
        cap = settings.fsrs_review_soft_limit
        remaining = settings.fsrs_new_cards_per_day - repo.count_reviewed_new_for_day(
            *service._utc_day_bounds(now))
        if cap <= 0:
            return []
        # Unrated siblings of a previously studied word do not consume another
        # word from the quota, but are still new cards in the progress display.
        selected = []
        unseen = {}
        for card_id, entry, started in repo.list_due_candidates(now, -1):
            if started:
                selected.append((card_id, entry))
                if len(selected) == cap:
                    break
            else:
                unseen.setdefault(entry, []).append(card_id)
        db = self.db.connect()
        new_ids = set()
        if selected:
            marks = ",".join("?" for _ in selected)
            new_ids = {r[0] for r in db.execute(
                f"SELECT id FROM vocabulary_review_cards WHERE last_reviewed_at_utc IS NULL AND id IN ({marks})",
                [i for i, _ in selected])}
        result = [_Candidate(e, i, i in new_ids) for i, e in selected]
        if remaining <= 0 or len(result) == cap:
            return result

        yesterday = (day - timedelta(days=1)).isoformat()
        rows = db.execute("""
            SELECT e.id, s.next_review_at, (SELECT x.id FROM vocabulary_contexts x
                WHERE x.vocabulary_entry_id=e.id ORDER BY x.created_at DESC,x.id DESC LIMIT 1),
                EXISTS (SELECT 1 FROM vocabulary_review_cards c WHERE c.vocabulary_entry_id=e.id
                        AND c.card_type IN ('spelling','meaning'))
            FROM vocabulary_entries e JOIN vocabulary_learning_state s ON s.vocabulary_entry_id=e.id
            WHERE e.created_at < ? AND s.status!='mastered'
            ORDER BY (e.created_at >= ?) DESC, e.created_at, e.id""", (day.isoformat(), yesterday))
        for entry, legacy, context, has_cards in rows:
            if entry in unseen:
                result.extend(_Candidate(entry, i, True) for i in unseen[entry][:cap-len(result)])
            elif not has_cards and service._legacy_due(legacy, now) <= now:
                result.extend(_Candidate(entry, None, True, context, kind)
                              for kind in ("spelling", "meaning")[:cap-len(result)])
            else:
                continue
            remaining -= 1
            if remaining <= 0 or len(result) == cap:
                break
        return result

    def review(self, settings, *, start=False, scope=None):
        now = self.fsrs.now()
        day = now.astimezone(self.fsrs.local_timezone).date()
        stamp = day.isoformat()
        db = self._ledger()
        row = db.execute("SELECT plan,completed FROM study_review_days WHERE day=?", (stamp,)).fetchone()
        if row and row["plan"] == "[]" and row["completed"]:
            return ReviewState(), []
        if row is None:
            candidates = self._candidates(settings, now, day)
            visible = [c for c in candidates if scope is None or c.entry in scope]
            if not start or not visible:
                new = sum(c.new for c in visible)
                return ReviewState(len(visible) - new, new), []
            # A scoped start shares the same global quota and card identities.
            plan = []
            created = {}
            with self.db.transaction() as conn:
                for candidate in candidates:
                    card_id = candidate.card_id
                    if card_id is None:
                        if candidate.entry not in created:
                            # Always create the pair together even at an odd soft limit.
                            pair = created[candidate.entry] = {}
                            for kind in ("spelling", "meaning"):
                                card = self.fsrs._initial_card(candidate.entry, candidate.context, kind, now)
                                self.fsrs.repository.create_card(conn, card, now)
                                pair[kind] = card.id
                        card_id = created[candidate.entry][candidate.kind]
                    plan.append([card_id, candidate.new])
                conn.execute("INSERT OR REPLACE INTO study_review_days VALUES (?,?,0)",
                             (stamp, json.dumps(plan)))
        else:
            plan = json.loads(row["plan"])
        bounds = self.fsrs._utc_day_bounds(now)
        ids = [pair[0] for pair in plan]
        marks = ",".join("?" for _ in ids)
        rows = db.execute(f"""SELECT c.id, c.vocabulary_entry_id, c.due_at_utc,
                EXISTS (SELECT 1 FROM vocabulary_review_logs l WHERE l.vocabulary_review_card_id=c.id
                    AND l.reviewed_at_utc>=? AND l.reviewed_at_utc<?) AS rated
            FROM vocabulary_review_cards c JOIN vocabulary_learning_state s ON s.vocabulary_entry_id=c.vocabulary_entry_id
            WHERE c.id IN ({marks}) AND c.is_suspended=0 AND s.status!='mastered'""",
            [x.isoformat(timespec="seconds") for x in bounds] + ids)
        states = {r["id"]: r for r in rows}
        ready, new, rated, deferred = [], 0, 0, 0
        for card_id, is_new in plan:
            card = states.get(card_id)
            if not card or (scope is not None and card["vocabulary_entry_id"] not in scope):
                continue
            if card["rated"]:
                rated += 1
            elif card["due_at_utc"] > now.isoformat(timespec="seconds"):
                deferred += 1
            else:
                ready.append(card_id)
                new += int(is_new)
        state = ReviewState(len(ready) - new, new, rated, deferred, started=True)
        if scope is None and state.done and row and not row["completed"]:
            with self.db.transaction() as conn:
                conn.execute("UPDATE study_review_days SET completed=1 WHERE day=?", (stamp,))
        items = self.fsrs.load_items(ready, scope) if start else []
        return state, items

    def week(self, state):
        today = self.today()
        first = today - timedelta(days=today.weekday())
        db = self._ledger()
        lessons = dict(db.execute("""SELECT substr(occurred_at,1,10),count(*) FROM learning_events
            WHERE event_type='course_lesson_completed' AND occurred_at>=? AND occurred_at<?
            GROUP BY substr(occurred_at,1,10)""",
            (first.isoformat(), (today + timedelta(days=1)).isoformat())))
        key = today.isoformat()
        # Save a no-card exemption only on a day with a real lesson completion.
        if state.done and not state.rated and lessons.get(key):
            with self.db.transaction() as conn:
                conn.execute("INSERT OR IGNORE INTO study_review_days VALUES (?, '[]', 1)", (key,))
        done = dict(db.execute("SELECT day,completed FROM study_review_days WHERE day BETWEEN ? AND ?",
                               (first.isoformat(), key)))
        done[key] = int(state.done)
        days = [(first + timedelta(days=i)).isoformat() for i in range(7)]
        return lessons.get(key, 0), [int(bool(lessons.get(d))) + done.get(d, 0) for d in days]
