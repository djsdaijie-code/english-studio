"""Additive storage for extra meanings. Original cards/logs keep all IDs and bytes.

Existing single-word cards use auto-incremented positive IDs. Extra meaning
cards use minus the immutable anchor context ID, including in saved day plans.
The two read views are local to this SQLite connection.
"""
import sqlite3


def prepare_senses(db: sqlite3.Connection):
    if db.execute("SELECT 1 FROM sqlite_temp_master WHERE name='all_word_logs'").fetchone():
        return
    db.execute("""CREATE TABLE IF NOT EXISTS word_sense_marks(
        context_id INTEGER PRIMARY KEY REFERENCES vocabulary_contexts(id) ON DELETE CASCADE,
        mastered INTEGER NOT NULL CHECK(mastered IN (0,1)))""")
    db.execute("""CREATE TABLE IF NOT EXISTS sense_review_cards(
        id INTEGER PRIMARY KEY CHECK(id < 0),
        vocabulary_entry_id INTEGER NOT NULL REFERENCES vocabulary_entries(id) ON DELETE CASCADE,
        vocabulary_context_id INTEGER NOT NULL UNIQUE REFERENCES vocabulary_contexts(id) ON DELETE CASCADE,
        card_type TEXT NOT NULL CHECK(card_type='meaning'),
        fsrs_card_json TEXT NOT NULL, due_at_utc TEXT NOT NULL, last_reviewed_at_utc TEXT,
        state TEXT NOT NULL, is_suspended INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        CHECK(id=-vocabulary_context_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS sense_review_logs(
        id INTEGER PRIMARY KEY, vocabulary_review_card_id INTEGER NOT NULL REFERENCES sense_review_cards(id) ON DELETE CASCADE,
        rating TEXT NOT NULL CHECK(rating IN ('again','hard','good','easy')),
        review_log_json TEXT NOT NULL, previous_card_json TEXT NOT NULL,
        reviewed_at_utc TEXT NOT NULL, created_at TEXT NOT NULL)""")
    db.execute("""CREATE INDEX IF NOT EXISTS idx_sense_logs_card ON
        sense_review_logs(vocabulary_review_card_id,reviewed_at_utc DESC)""")
    db.execute("""CREATE TEMP VIEW all_word_cards AS
        SELECT * FROM vocabulary_review_cards UNION ALL SELECT * FROM sense_review_cards""")
    db.execute("""CREATE TEMP VIEW all_word_logs AS
        SELECT * FROM vocabulary_review_logs UNION ALL SELECT * FROM sense_review_logs""")


def create_sense_card(db, card, now):
    stamp = now.isoformat(timespec="seconds")
    card.id = -card.vocabulary_context_id
    db.execute("""INSERT INTO sense_review_cards
        (id,vocabulary_entry_id,vocabulary_context_id,card_type,fsrs_card_json,due_at_utc,state,created_at,updated_at)
        VALUES(?,?,?,'meaning',?,?,?,?,?) ON CONFLICT(id) DO NOTHING""",
        (card.id, card.vocabulary_entry_id, card.vocabulary_context_id, card.fsrs_card_json,
         stamp, card.state, stamp, stamp))
    return card.id
