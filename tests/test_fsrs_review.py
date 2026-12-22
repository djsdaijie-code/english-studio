from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3

import pytest

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.database.manager import DatabaseManager
from english_typing_trainer.database.migrations import MigrationRunner
from english_typing_trainer.services.fsrs_review import FsrsReviewService
from english_typing_trainer.ui.fsrs_review_page import FsrsReviewPage
from english_typing_trainer.ui.main_window import MainWindow
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now += timedelta(seconds=seconds)


def make_service(tmp_path: Path, clock: Clock):
    context = build_app_context(data_dir=tmp_path / "data")
    service = FsrsReviewService(context.database, now_provider=clock)
    context.fsrs_review_service = service
    return context, service


def add_word(context, word: str = "English", sentence: str = "English helps people communicate."):
    return context.vocabulary_learning_service.collect(word, sentence=sentence)


def test_schema_10_creates_fsrs_tables_and_defaults(tmp_path: Path) -> None:
    context = build_app_context(data_dir=tmp_path / "data")
    try:
        connection = context.database.connect()
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert context.database.get_schema_version() == 13
        assert {"fsrs_profiles", "vocabulary_review_cards", "vocabulary_review_logs", "dictation_attempts"} <= tables
        values = {row[0]: row[1] for row in connection.execute("SELECT key,value FROM settings")}
        assert values["fsrs_desired_retention"] == "0.90"
        assert values["fsrs_new_cards_per_day"] == "20"
    finally:
        context.database.close()


def test_v8_to_v10_backup_and_rollback(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data"
    data.mkdir()
    database_path = data / "typing_trainer.db"
    connection = sqlite3.connect(database_path)
    runner = MigrationRunner()
    connection.execute("CREATE TABLE schema_version(version INTEGER NOT NULL)")
    for version in range(1, 9):
        getattr(runner, f"_apply_version_{version}")(connection)
    connection.commit()
    connection.close()
    manager = DatabaseManager(database_path)
    manager.initialize()
    try:
        assert manager.get_schema_version() == 13
        assert list((data / "backups").glob("typing_trainer-v8-*.db"))
    finally:
        manager.close()

    broken = tmp_path / "broken.db"
    connection = sqlite3.connect(broken)
    connection.execute("CREATE TABLE schema_version(version INTEGER NOT NULL)")
    runner = MigrationRunner()
    for version in range(1, 9):
        getattr(runner, f"_apply_version_{version}")(connection)
    original = runner._apply_version_10
    monkeypatch.setattr(runner, "_apply_version_10", lambda _connection: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        runner.migrate(connection)
    assert connection.execute("SELECT version FROM schema_version").fetchone()[0] == 8
    monkeypatch.setattr(runner, "_apply_version_10", original)
    connection.close()


def test_new_cards_keep_spelling_and_meaning_independent(tmp_path: Path) -> None:
    clock = Clock(datetime(2026, 7, 13, 8, 0, tzinfo=timezone.utc))
    context, service = make_service(tmp_path, clock)
    try:
        add_word(context, "OpenAI")
        queue = service.build_today_queue(new_limit=20)
        assert [(item.card.card_type, item.target_word) for item in queue.items] == [("spelling", "OpenAI"), ("meaning", "OpenAI")]
        spelling, meaning = queue.items
        updated = service.rate(spelling.card.id or 0, "good")
        assert updated.last_reviewed_at_utc == clock.now
        assert service.repository.get_card(meaning.card.id or 0).last_reviewed_at_utc is None
        log = context.database.connect().execute("SELECT rating,review_log_json FROM vocabulary_review_logs").fetchone()
        assert log["rating"] == "good" and '"rating": 3' in log["review_log_json"]
    finally:
        context.database.close()


def test_preview_and_reopening_queue_respect_word_and_card_limits(tmp_path: Path) -> None:
    clock = Clock(datetime(2026, 7, 13, 8, 0, tzinfo=timezone.utc))
    context, service = make_service(tmp_path, clock)
    try:
        for word in ("English", "OpenAI", "model", "review"):
            add_word(context, word)
        connection = context.database.connect()
        changes = connection.total_changes
        for _ in range(2):
            assert service.preview_today_count(new_limit=2, soft_limit=3) == 3
        assert connection.total_changes == changes
        assert service.preview_today_count(new_limit=0) == 0
        assert service.preview_today_count(soft_limit=0) == 0
        queue = service.build_today_queue(new_limit=2, soft_limit=3)
        assert queue.new_count == len(queue.items) == 3
        assert [item.target_word for item in queue.items] == ["English", "English", "OpenAI"]
        for _ in range(2):
            assert service.preview_today_count(new_limit=2) == 4
            reopened = service.build_today_queue(new_limit=2)
            assert [item.target_word for item in reopened.items] == ["English", "English", "OpenAI", "OpenAI"]
        assert connection.execute("SELECT COUNT(*) FROM vocabulary_review_cards").fetchone()[0] == 4
        assert service.preview_today_count(new_limit=1) == 2
        assert service.preview_today_count(new_limit=0) == 0
    finally:
        context.database.close()


def test_first_rating_per_word_resets_at_local_midnight_and_old_reviews_do_not_count(tmp_path: Path) -> None:
    clock = Clock(datetime(2026, 7, 13, 15, 59, tzinfo=timezone.utc))
    context, service = make_service(tmp_path, clock)
    service.local_timezone = timezone(timedelta(hours=8))
    try:
        for word in ("English", "OpenAI", "model"):
            add_word(context, word)
        spelling, meaning = service.build_today_queue(new_limit=1).items
        service.rate(spelling.card.id, "easy")
        assert service.preview_today_count(new_limit=1) == 1
        assert [item.card.id for item in service.build_today_queue(new_limit=1).items] == [meaning.card.id]

        clock.advance(60)
        assert service.preview_today_count(new_limit=1) == 3
        queue = service.build_today_queue(new_limit=1)
        assert [item.target_word for item in queue.items] == ["English", "OpenAI", "OpenAI"]
        service.rate(meaning.card.id, "easy")
        assert service.repository.count_reviewed_new_for_day(*service._utc_day_bounds(clock.now)) == 0
        assert service.preview_today_count(new_limit=1) == 2
        for item in queue.items[1:]:
            service.rate(item.card.id, "easy")
        assert service.repository.count_reviewed_new_for_day(*service._utc_day_bounds(clock.now)) == 1
        assert service.preview_today_count(new_limit=1) == 0
        assert service.build_today_queue(new_limit=1).items == []
    finally:
        context.database.close()


def test_partial_queue_creation_rolls_back_and_can_be_retried(tmp_path: Path) -> None:
    clock = Clock(datetime(2026, 7, 13, 8, 0, tzinfo=timezone.utc))
    context, service = make_service(tmp_path, clock)
    try:
        add_word(context, "English")
        add_word(context, "OpenAI")
        connection = context.database.connect()
        connection.execute(
            """CREATE TEMP TRIGGER fail_second_word BEFORE INSERT ON vocabulary_review_cards
               WHEN (SELECT COUNT(*) FROM vocabulary_review_cards) = 3
               BEGIN SELECT RAISE(ABORT, 'simulated failure'); END"""
        )
        with pytest.raises(sqlite3.IntegrityError, match="simulated failure"):
            service.build_today_queue()
        assert connection.execute("SELECT COUNT(*) FROM vocabulary_review_cards").fetchone()[0] == 0
        connection.execute("DROP TRIGGER fail_second_word")
        assert len(service.build_today_queue().items) == 4
    finally:
        context.database.close()


def test_unrated_course_cards_share_quota_and_never_displace_started_words(tmp_path: Path) -> None:
    clock = Clock(datetime(2026, 7, 13, 8, 0, tzinfo=timezone.utc))
    context, service = make_service(tmp_path, clock)
    try:
        new = add_word(context, "OpenAI")
        service.ensure_entry_cards(new.entry.id, new.context.id)
        old = add_word(context, "English")
        spelling, meaning = service.ensure_entry_cards(old.entry.id, old.context.id)
        service.rate(spelling.id, "easy")
        assert service.preview_today_count(new_limit=1) == 1
        assert service.build_today_queue(new_limit=0).items[0].card.id == meaning.id
        assert service.build_today_queue(new_limit=2, soft_limit=1).items[0].card.id == meaning.id
        assert service.preview_today_count(new_limit=2) == 3
    finally:
        context.database.close()


def test_future_legacy_due_does_not_hide_the_next_available_word(tmp_path: Path) -> None:
    clock = Clock(datetime(2026, 7, 13, 8, 0, tzinfo=timezone.utc))
    context, service = make_service(tmp_path, clock)
    try:
        future = add_word(context, "English")
        state = context.vocabulary_learning_service.repository.get_state(future.entry.id)
        state.next_review_at = clock.now + timedelta(days=2)
        with context.database.transaction() as connection:
            context.vocabulary_learning_service.repository.update_state(connection, state)
        add_word(context, "OpenAI")
        assert service.preview_today_count(new_limit=1) == 2
        assert [item.target_word for item in service.build_today_queue(new_limit=1).items] == ["OpenAI", "OpenAI"]
    finally:
        context.database.close()


def test_legacy_listening_cards_are_preserved_but_not_queued(tmp_path: Path) -> None:
    clock = Clock(datetime(2026, 7, 13, 8, 0, tzinfo=timezone.utc))
    context, service = make_service(tmp_path, clock)
    try:
        collected = add_word(context, "English")
        queue = service.build_today_queue(new_limit=20)
        sample = queue.items[0].card
        stamp = clock.now.isoformat()
        context.database.connect().execute(
            """INSERT INTO vocabulary_review_cards(
                   vocabulary_entry_id, vocabulary_context_id, card_type,
                   fsrs_card_json, due_at_utc, state, is_suspended,
                   created_at, updated_at
               ) VALUES (?, ?, 'listening', ?, ?, 'learning', 0, ?, ?)""",
            (
                collected.entry.id,
                collected.context.id,
                sample.fsrs_card_json,
                stamp,
                stamp,
                stamp,
            ),
        )
        context.database.connect().commit()

        filtered = service.build_today_queue(new_limit=20)
        assert {item.card.card_type for item in filtered.items} == {
            "spelling",
            "meaning",
        }
        assert filtered.due_count == 2
        assert context.database.connect().execute(
            "SELECT COUNT(*) FROM vocabulary_review_cards"
        ).fetchone()[0] == 3
    finally:
        context.database.close()


@pytest.mark.parametrize("rating", ["again", "hard", "good", "easy"])
def test_fsrs_accepts_all_ratings_and_persists_restart(tmp_path: Path, rating: str) -> None:
    clock = Clock(datetime(2026, 7, 13, 8, 0, tzinfo=timezone.utc))
    context, service = make_service(tmp_path, clock)
    try:
        add_word(context)
        card = service.build_today_queue().items[0].card
        updated = service.rate(card.id or 0, rating)
        assert updated.state in {"learning", "review", "relearning"}
        context.database.close()
        reopened = build_app_context(data_dir=tmp_path / "data")
        try:
            stored = reopened.fsrs_review_service.repository.get_card(card.id or 0)
            assert stored is not None and stored.fsrs_card_json.startswith("{")
            assert reopened.database.connect().execute("SELECT COUNT(*) FROM vocabulary_review_logs").fetchone()[0] == 1
        finally:
            reopened.database.close()
    finally:
        context.database.close()


def test_old_next_review_is_initial_due_reference_and_queue_limits(tmp_path: Path) -> None:
    clock = Clock(datetime(2026, 7, 13, 8, 0, tzinfo=timezone.utc))
    context, service = make_service(tmp_path, clock)
    try:
        collected = add_word(context)
        state = context.vocabulary_learning_service.repository.get_state(collected.entry.id)
        state.next_review_at = clock.now + timedelta(days=2)
        with context.database.transaction() as connection:
            context.vocabulary_learning_service.repository.update_state(connection, state)
        assert service.build_today_queue(new_limit=1).items == []
        cards = service._create_initial_cards(collected.entry.id, collected.context.id, state.next_review_at.isoformat(), clock.now)
        assert all(item.card.due_at_utc > clock.now for item in cards)
        assert service.build_today_queue(new_limit=1).items == []
    finally:
        context.database.close()


def test_defer_suspend_and_delete_do_not_create_fake_rating(tmp_path: Path) -> None:
    clock = Clock(datetime(2026, 7, 13, 8, 0, tzinfo=timezone.utc))
    context, service = make_service(tmp_path, clock)
    try:
        collected = add_word(context, "API")
        card = service.build_today_queue().items[0].card
        service.defer(card.id or 0)
        assert context.database.connect().execute("SELECT COUNT(*) FROM vocabulary_review_logs").fetchone()[0] == 0
        service.suspend_entry(collected.entry.id or 0)
        assert service.build_today_queue().items == []
        context.vocabulary_learning_service.delete(collected.entry.id or 0)
        assert context.database.connect().execute("SELECT COUNT(*) FROM vocabulary_review_cards").fetchone()[0] == 0
    finally:
        context.database.close()


def test_retention_profiles_and_local_midnight_bounds(tmp_path: Path) -> None:
    clock = Clock(datetime(2026, 7, 13, 15, 59, tzinfo=timezone.utc))
    context, service = make_service(tmp_path, clock)
    try:
        assert service.set_desired_retention(0.93).desired_retention == 0.93
        with pytest.raises(ValueError):
            service.set_desired_retention(0.91)
        start, end = service._utc_day_bounds(clock.now)
        assert end > start and end - start in {timedelta(hours=23), timedelta(hours=24), timedelta(hours=25)}
    finally:
        context.database.close()


def test_review_page_strict_spelling_and_rating_ui(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    clock = Clock(datetime(2026, 7, 13, 8, 0, tzinfo=timezone.utc))
    context, service = make_service(tmp_path, clock)
    try:
        add_word(context, "English")
        item = service.build_today_queue().items[0]
        page = FsrsReviewPage()
        ratings: list[tuple[int, str]] = []
        page.rating_requested.connect(lambda card_id, rating: ratings.append((card_id, rating)))
        page.load_queue([item])
        for character in "english":
            page._key(QKeyEvent(QKeyEvent.Type.KeyPress, 0, Qt.KeyboardModifier.NoModifier, character))
        assert page.input.toPlainText() == "english"
        assert page.errors == 1
        assert all(not button.isHidden() for button in page.rating_buttons)
        page._rate("again")
        application.processEvents()
        assert ratings == [(item.card.id, "again")]
    finally:
        context.database.close()


def test_review_page_hides_answers_and_blocks_duplicate_ratings(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    clock = Clock(datetime(2026, 7, 13, 8, 0, tzinfo=timezone.utc))
    context, service = make_service(tmp_path, clock)
    try:
        sentence = "Don’t stop. Don't give up."
        add_word(context, "Don't", sentence)
        add_word(context, "English", "")
        queue = service.build_today_queue()
        page = FsrsReviewPage()
        ratings = []
        page.rating_requested.connect(lambda card_id, rating: ratings.append((card_id, rating)))
        page.load_queue(queue.items)
        assert page.context.text() == "___ stop. ___ give up."
        page._key(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, "\r"))
        assert page.typed == ""
        page._rate("good")
        assert not ratings
        page.reveal.click()
        assert "Don't" in page.feedback.text()
        assert page.context.text() == sentence
        page.rating_buttons[0].click()
        page.rating_buttons[0].click()
        application.processEvents()
        assert ratings == [(queue.items[0].card.id, "again")]
        assert page.current == queue.items[1]
        assert page.input.isHidden()
        page._skip()
        assert not page.input.isHidden()
        page._defer()
        page.reveal.click()
        page.rating_buttons[2].click()
        assert page.current is None
        assert not page.feedback.text()
        assert page.prompt.text() == "已评分 2 张"
        assert page.context.text() == "稍后复习 1 张 · 跳过 1 张"
        page.load_queue([queue.items[2]])
        page.reveal.click()
        assert "English" in page.feedback.text()
        page._rate("hard")
        assert page.prompt.text() == "已评分 1 张"
        assert page.context.text() == "稍后复习 0 张 · 跳过 0 张"
    finally:
        context.database.close()


def test_special_practice_today_review_routes_to_fsrs_queue(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    context = build_app_context(data_dir=tmp_path / "data")
    try:
        context.vocabulary_learning_service.collect("English", sentence="English helps people communicate.")
        window = MainWindow(context)
        window.special_practice_page.start_today_review_requested.emit()
        application.processEvents()
        assert window.stack.currentWidget() is window.fsrs_review_page
        assert window.fsrs_review_page.current is not None
        window.close()
    finally:
        context.database.close()
