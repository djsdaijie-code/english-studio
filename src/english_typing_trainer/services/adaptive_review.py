"""Per-word practice difficulty. Scheduling and review logs remain in FSRS."""
from __future__ import annotations

import json
import random
import re
from dataclasses import asdict, dataclass

from english_typing_trainer.services.lexicon import lemma
from english_typing_trainer.services.context_gloss import clean_meaning
from english_typing_trainer.services.study_words import _BASIC, _HINTS


class ReviewExpired(Exception):
    """A stale page must not award another rating or rate yesterday's task."""


@dataclass
class Attempt:
    day: str
    entry: int
    level: int
    streak: int = 0
    stage: int = 0
    copies: int = 0
    hints: int = 0
    helped: bool = False
    wrong: bool = False
    fallback: bool = False
    seed: int = 0
    card_id: int = 0
    meaning_only: bool = False

    def outcome(self):
        if self.meaning_only:
            rating = "again" if self.wrong else "hard" if self.helped or self.fallback else "good"
            return rating, self.level, self.streak
        if self.wrong:
            return "again", max(1, self.level - 1), 0
        if self.helped:
            return "hard", min(self.level, self.stage), 0
        if self.fallback:
            return "hard", self.level, self.streak
        if self.streak >= 1:
            return "good", min(5, self.level + 1), 0
        return "good", self.level, self.streak + 1


class AdaptiveReview:
    def __init__(self, daily):
        self.daily = daily
        self.db = daily.db
        self.db.connect().execute("""CREATE TABLE IF NOT EXISTS adaptive_word_reviews (
            entry_id INTEGER NOT NULL REFERENCES vocabulary_entries(id) ON DELETE CASCADE,
            day TEXT NOT NULL, attempt TEXT NOT NULL, rating TEXT, next_level INTEGER, streak INTEGER,
            PRIMARY KEY(entry_id,day))""")

    def begin(self, item, ids):
        day = self.daily.today().isoformat()
        marks = ",".join("?" for _ in ids)
        conn = self.db.connect()
        last = conn.execute(f"""SELECT * FROM adaptive_word_reviews WHERE entry_id IN ({marks})
            AND day<=? ORDER BY day DESC LIMIT 1""", [*ids, day]).fetchone()
        streak = 0
        if last and not last["rating"]:
            attempt = Attempt(**json.loads(last["attempt"]))
            if attempt.card_id and attempt.card_id != item.card.id and (attempt.meaning_only or item.sense_review):
                return self._new(item, day, attempt.level, attempt.streak)
            attempt.day = day
            attempt.card_id = item.card.id
            return attempt
        if last and last["day"] == day:
            raise ReviewExpired
        if last:
            level, streak = last["next_level"], last["streak"]
        else:
            # Seed previously studied words from actual history, never from age alone.
            logs = conn.execute(f"""SELECT l.rating FROM vocabulary_review_logs l
                JOIN vocabulary_review_cards c ON c.id=l.vocabulary_review_card_id
                WHERE c.vocabulary_entry_id IN ({marks}) AND c.card_type IN ('spelling','meaning')
                ORDER BY l.reviewed_at_utc DESC,l.id DESC LIMIT 8""", ids)
            wins = 0
            for (rating,) in logs:
                if rating not in ("good", "easy"):
                    break
                wins += 1
            familiar = conn.execute(f"""SELECT max(familiarity_level) FROM vocabulary_learning_state
                WHERE vocabulary_entry_id IN ({marks})""", ids).fetchone()[0] or 0
            level = min(5, 1 + max(wins // 2, min(3, familiar)))
        return self._new(item, day, level, streak)

    def _new(self, item, day, level, streak):
        return Attempt(day, item.entry.id, level, streak, 3 if item.sense_review else level,
                       seed=random.getrandbits(48), card_id=item.card.id, meaning_only=item.sense_review)

    def save(self, attempt):
        if attempt.day != self.daily.today().isoformat():
            raise ReviewExpired
        with self.db.transaction() as db:
            result = db.execute("""INSERT INTO adaptive_word_reviews (entry_id,day,attempt)
                VALUES (?,?,?) ON CONFLICT(entry_id,day) DO UPDATE SET attempt=excluded.attempt
                WHERE rating IS NULL""", (attempt.entry, attempt.day, json.dumps(asdict(attempt))))
            if not result.rowcount:
                raise ReviewExpired

    def finish(self, item, attempt):
        rating, level, streak = attempt.outcome()
        def record(db):
            if attempt.day != self.daily.today().isoformat():
                raise ReviewExpired
            roots, rated = self.daily._groups(self.daily.fsrs.now())
            if roots.get(item.entry.id) in rated:
                raise ReviewExpired
            updated = db.execute("""UPDATE adaptive_word_reviews SET rating=?,next_level=?,streak=?,attempt=?
                WHERE entry_id=? AND day=? AND rating IS NULL""",
                (rating, level, streak, json.dumps(asdict(attempt)), attempt.entry, attempt.day))
            if updated.rowcount != 1:
                raise ReviewExpired
        self.daily.fsrs.rate(item.card.id, rating, before_record=record)


def choices(word, meaning, stage, seed, entries, phonetic=""):
    """Use distinct local forms/senses; the saved random seed survives reopening."""
    rng = random.Random(seed)
    target = lemma(word)
    senses = {meaning}
    bank = []
    roots = {target}
    for row in entries.values():
        if row["root"] == target:
            senses.update(s.meaning for s in row["sources"])
        elif phonetic and row["phonetic"] == phonetic:
            roots.add(row["root"])
        else:
            bank.extend((s.form, s.meaning) for s in row["sources"])
    rng.shuffle(bank)
    generic = list((_HINTS | _BASIC).items())
    rng.shuffle(generic)
    if stage == 2:
        def similarity(pair):
            other = pair[0] or ""
            return (other[:1].lower() != word[:1].lower(), abs(len(other) - len(word)))
        bank.sort(key=similarity)
        generic.sort(key=similarity)
    bank.extend(generic)
    options = [word if stage == 2 else meaning]
    excluded = set()
    for text in senses:
        excluded.update(re.findall("[一-龥]+", text or ""))
    for form, gloss in bank:
        if not form or lemma(form) in roots or not re.fullmatch("[a-zA-Z'-]{2,20}", form):
            continue
        if stage == 2:
            if abs(len(form) - len(word)) > 4:
                continue
            value = form
        else:
            value = clean_meaning(gloss, form)
            parts = re.findall("[一-龥]+", value)
            if not parts or len(value) > 13 or any(a in b or b in a for a in parts for b in excluded):
                continue
            excluded.update(parts)
        options.append(value)
        roots.add(lemma(form))
        if len(options) == 4:
            rng.shuffle(options)
            return options
    return []
