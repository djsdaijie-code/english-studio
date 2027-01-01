"""A local calendar day of tasks, independent of the duration check-in ledger."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import json

from english_typing_trainer.services.fsrs_review import FsrsReviewService
from english_typing_trainer.services.lexicon import lemma
from english_typing_trainer.services.word_books import WordBooks
from english_typing_trainer.database.sense_reviews import create_sense_card, prepare_senses
from english_typing_trainer.database.vocabulary_learning_repository import VocabularyLearningRepository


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
            return f"{self.due} 个待复习词   ·   {self.new} 个新词"
        if self.deferred:
            return f"{self.deferred} 个词已推迟，到时可继续"
        return f"今天已复习 {self.rated} 个词" if self.rated else "今天没有待复习的词"


@dataclass(frozen=True)
class _Candidate:
    entry: int
    card_id: int | None
    new: bool
    context: int | None = None


class BookScope(dict):
    """A book can contain several meanings of the same entry."""
    def __init__(self, rows):
        super().__init__()
        self.context_ids = set()
        for row in rows:
            for source in row["selected_sources"]:
                self.setdefault(source.entry_id, source.context_id)
                self.context_ids.add(source.context_id)


def _example(sense, scope):
    if scope is None:
        return sense.sample
    ids = scope.context_ids if isinstance(scope, BookScope) else set(scope.values())
    return next((s for s in sense.sources if s.context_id in ids), None)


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

    def _groups(self, now):
        bounds = [t.isoformat(timespec="seconds") for t in self.fsrs._utc_day_bounds(now)]
        db = self.db.connect()
        prepare_senses(db)
        roots = {i: lemma(word) for i, word in db.execute("SELECT id,normalized_word FROM vocabulary_entries")}
        rated = {roots[r[0]] for r in db.execute("""
            SELECT DISTINCT c.vocabulary_entry_id FROM all_word_logs l
            JOIN all_word_cards c ON c.id=l.vocabulary_review_card_id
            WHERE l.reviewed_at_utc>=? AND l.reviewed_at_utc<? AND c.card_type IN ('meaning','spelling')
        """, bounds)}
        return roots, rated

    def _multi_candidate(self, row, now, cutoff, scope, unfinished):
        """One due item per headword, with an independent clock per meaning."""
        stamp = now.isoformat(timespec="seconds")
        senses = row["senses"]
        spelling = row["spelling"]
        if spelling and spelling["is_suspended"] and any(s.primary and s.suspended for s in senses):
            return None
        known = bool((spelling and spelling["last_reviewed_at_utc"]) or
                     any(s.mastered or s.reviewed for s in senses))
        if not known and row["created_at"] >= cutoff:
            return None
        active = [s for s in senses if not s.mastered and not s.suspended and s.sample.meaning
                  and (s.primary or s.reviewed or s.created < cutoff)]
        if not active:
            return None
        # Preserve a pending answer across restarts and switches between
        # a daily session and extra practice, even after another collection.
        if unfinished:
            paused = next((s for s in active if s.card_id == unfinished and s.due <= stamp), None)
            if paused:
                return _Candidate(paused.sample.entry_id, paused.card_id, not known, paused.anchor)
            if spelling and spelling["id"] == unfinished and spelling["due_at_utc"] <= stamp:
                focus = next((s for s in active if s.includes(spelling["vocabulary_context_id"])), active[0])
                return _Candidate(spelling["vocabulary_entry_id"], unfinished, not known, focus.anchor)
        scoped = [s for s in active if _example(s, scope)]
        active = scoped or active
        primary = next((s for s in senses if s.primary), None)
        choices = []
        if not spelling and not primary.card_id and primary in active:
            if self.fsrs._legacy_due(row["next_review_at"], now) <= now:
                choices.append((0, "", primary.anchor, _Candidate(primary.sample.entry_id, None, not known, primary.anchor)))
        elif spelling and not spelling["is_suspended"] and spelling["due_at_utc"] <= stamp:
            focus = primary if primary in active else active[0]
            choices.append((1 if known else 0, spelling["due_at_utc"], focus.anchor,
                            _Candidate(spelling["vocabulary_entry_id"], spelling["id"], not known, focus.anchor)))
        for s in active:
            if s.due > stamp or (s.primary and not s.card_id):
                continue
            # New meanings get a first appearance before another spelling drill.
            priority = 0 if not s.reviewed and known else 1
            choices.append((priority, s.due, s.anchor,
                            _Candidate(s.sample.entry_id, s.card_id or -s.anchor, not known, s.anchor)))
        return min(choices, key=lambda c:c[:3])[-1] if choices else None

    def _candidates(self, settings, now, day, roots, rated, extra, multi, scope):
        service = self.fsrs
        repo = service.repository
        cap = settings.fsrs_review_soft_limit
        remaining = settings.fsrs_new_cards_per_day - repo.count_reviewed_new_for_day(
            *service._utc_day_bounds(now))
        if cap <= 0:
            return []
        # Keep the oldest due card per family. Never reset its sibling's FSRS state.
        seen = set(rated)
        # A postponed word must not immediately reappear via its other card
        # when switching between daily and extra practice.
        db = self.db.connect()
        unfinished = {}
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='adaptive_word_reviews'").fetchone():
            seen.update(roots[i] for i, in db.execute("""
                SELECT c.vocabulary_entry_id FROM adaptive_word_reviews a
                JOIN all_word_cards c ON c.id=json_extract(a.attempt, '$.card_id')
                WHERE a.day=? AND a.rating IS NULL AND c.due_at_utc>?
            """, (day.isoformat(), now.isoformat(timespec="seconds"))))
            if multi:
                for eid, cid, rating in db.execute("""SELECT entry_id,json_extract(attempt,'$.card_id'),rating
                        FROM adaptive_word_reviews JOIN (
                            SELECT entry_id,max(day) day FROM adaptive_word_reviews WHERE day<=? GROUP BY entry_id
                        ) USING(entry_id,day) ORDER BY day DESC""", (day.isoformat(),)):
                    if roots.get(eid) in multi:
                        unfinished.setdefault(roots[eid], None if rating else cid)
                        if len(unfinished) == len(multi):
                            break
        result = []
        unseen = {}
        cutoff = day + timedelta(days=int(extra))
        pending = {}
        for root, row in multi.items():
            if root in seen:
                continue
            candidate = self._multi_candidate(row, now, cutoff.isoformat(), scope, unfinished.get(root))
            if not candidate:
                continue
            if candidate.new:
                pending[root] = candidate
            else:
                result.append(candidate)
                seen.add(root)
        for card_id, entry, started in repo.list_due_candidates(now, -1):
            root = roots[entry]
            if root in seen or root in multi:
                continue
            if started:
                result.append(_Candidate(entry, card_id, False))
                seen.add(root)
                if not multi and len(result) == cap:
                    return result
            else:
                unseen.setdefault(entry, card_id)
        if multi and len(result) >= cap:
            # Polysemous words share the same limit and due-date ordering
            # as the rest of the vocabulary.
            due = dict(db.execute("SELECT id,due_at_utc FROM all_word_cards"))
            result.sort(key=lambda c: due.get(c.card_id, now.isoformat(timespec="seconds")))
            return result[:cap]
        if remaining <= 0:
            return result
        yesterday = (day - timedelta(days=1)).isoformat()
        rows = self.db.connect().execute("""
            SELECT e.id, s.next_review_at, (SELECT x.id FROM vocabulary_contexts x
                WHERE x.vocabulary_entry_id=e.id ORDER BY x.created_at DESC,x.id DESC LIMIT 1),
                EXISTS (SELECT 1 FROM vocabulary_review_cards c WHERE c.vocabulary_entry_id=e.id
                        AND c.card_type IN ('spelling','meaning'))
            FROM vocabulary_entries e JOIN vocabulary_learning_state s ON s.vocabulary_entry_id=e.id
            WHERE e.created_at < ? AND s.status!='mastered'
            ORDER BY (e.created_at >= ?) DESC, e.created_at, e.id""", (cutoff.isoformat(), yesterday))
        for entry, legacy, context, has_cards in rows:
            if roots[entry] in seen:
                continue
            if roots[entry] in multi:
                if roots[entry] not in pending:
                    continue
                result.append(pending[roots[entry]])
            elif entry in unseen:
                result.append(_Candidate(entry, unseen[entry], True))
            elif not has_cards and service._legacy_due(legacy, now) <= now:
                result.append(_Candidate(entry, None, True, context))
            else:
                continue
            seen.add(roots[entry])
            remaining -= 1
            if remaining <= 0 or len(result) == cap:
                break
        return result

    def review(self, settings, *, start=False, scope=None, extra=False):
        now = self.fsrs.now()
        day = now.astimezone(self.fsrs.local_timezone).date()
        stamp = day.isoformat()
        db = self._ledger()
        roots, rated_today = self._groups(now)
        scope_roots = None if scope is None else {roots[e] for e in scope if e in roots}
        row = None if extra else db.execute(
            "SELECT plan,completed FROM study_review_days WHERE day=?", (stamp,)).fetchone()
        if row and row["plan"] == "[]" and row["completed"]:
            return ReviewState(), []
        multi = {}
        if db.execute("""SELECT 1 FROM vocabulary_contexts GROUP BY vocabulary_entry_id
                      HAVING count(*)>1 LIMIT 1""").fetchone() or len(set(roots.values())) < len(roots):
            books = WordBooks(self.fsrs)
            multi = {k:r for k,r in books.entries.items() if r["sense_count"] > 1}
        if row is None:
            candidates = self._candidates(settings, now, day, roots, rated_today, extra, multi, scope)
            visible = [c for c in candidates if scope_roots is None or roots[c.entry] in scope_roots]
            if scope is not None and multi:
                visible = [c for c in visible if roots[c.entry] not in multi or
                           _example(books.sense_for[c.context], scope)]
            if not start or not visible:
                new = sum(c.new for c in visible)
                return ReviewState(len(visible) - new, new), []
            plan = []
            with self.db.transaction() as conn:
                for candidate in candidates:
                    card_id = candidate.card_id
                    if card_id is None:
                        for kind in ("spelling", "meaning"):
                            card = self.fsrs._initial_card(candidate.entry, candidate.context, kind, now)
                            self.fsrs.repository.create_card(conn, card, now)
                            if kind == "spelling":
                                card_id = card.id
                    elif card_id < 0:
                        card = self.fsrs._initial_card(candidate.entry, candidate.context, "meaning", now)
                        create_sense_card(conn, card, now)
                    pair = [card_id, candidate.new]
                    if roots[candidate.entry] in multi:
                        pair.append(candidate.context)
                    plan.append(pair)
                if not extra:
                    conn.execute("INSERT INTO study_review_days VALUES (?,?,0)", (stamp, json.dumps(plan)))
        else:
            plan = json.loads(row["plan"])
        ids = [pair[0] for pair in plan]
        marks = ",".join("?" for _ in ids)
        rows = db.execute(f"""SELECT c.id, c.vocabulary_entry_id, c.due_at_utc,c.vocabulary_context_id,s.status
            FROM all_word_cards c JOIN vocabulary_learning_state s ON s.vocabulary_entry_id=c.vocabulary_entry_id
            WHERE c.id IN ({marks}) AND c.is_suspended=0""", ids)
        states = {r["id"]: r for r in rows}
        # Version 2.6 plans may contain both cards. Respect either rating or deferral.
        grouped = {}
        preferred = {}
        for card_id, is_new, *anchor in plan:
            card = states.get(card_id)
            if not card:
                continue
            root = roots[card["vocabulary_entry_id"]]
            if root in multi:
                sense = books.sense_for.get(anchor[0] if anchor else card["vocabulary_context_id"])
                if not sense or (sense.mastered and root not in rated_today):
                    continue
                example = _example(sense, scope)
                if not example:
                    continue
                preferred[card_id] = example.context_id
            elif card["status"] == "mastered":
                continue
            if scope_roots is None or root in scope_roots:
                grouped.setdefault(root, []).append((card, is_new))
        ready, new, rated, deferred = [], 0, 0, 0
        for root, pairs in grouped.items():
            if root in rated_today:
                rated += 1
            elif any(c["due_at_utc"] > now.isoformat(timespec="seconds") for c, _ in pairs):
                deferred += 1
            else:
                ready.append(pairs[0][0]["id"])
                new += int(all(is_new for _, is_new in pairs))
        state = ReviewState(len(ready) - new, new, rated, deferred, started=True)
        if scope is None and state.done and row and not row["completed"]:
            with self.db.transaction() as conn:
                conn.execute("UPDATE study_review_days SET completed=1 WHERE day=?", (stamp,))
        items = self.fsrs.load_items(ready, scope) if start else []
        if items and (scope or preferred):
            # A different inflection may supply the sentence in the selected book.
            by_root = {roots[i]: context for i, context in (scope or {}).items() if i in roots and context}
            for item in items:
                cid = preferred.get(item.card.id)
                if cid:
                    item.sense_review = item.card.card_type == "meaning"
                elif scope and item.entry.id not in scope:
                    cid = by_root.get(roots[item.entry.id])
                if cid:
                    item.context = self.fsrs._resolve_context(VocabularyLearningRepository(self.db.connect).get_context(cid))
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
