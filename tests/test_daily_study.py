"""Real SQLite, FSRS and Qt controls, with no external services or user data."""
from datetime import datetime, timedelta, timezone

import pytest
from PySide6.QtCore import Qt, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.models.learning import LearningEvent
from english_typing_trainer.models.settings import AppSettings
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.daily_study import DailyStudy, ReviewState
from english_typing_trainer.ui.main_window import MainWindow


@pytest.fixture()
def ctx(tmp_path):
    app = QApplication.instance() or QApplication([])
    context = build_app_context(data_dir=tmp_path / "study", credential_store=MemoryCredentialStore("test"))
    yield context
    context.database.close()
    app.processEvents()


def collect(ctx, word, ago=1, sentence=""):
    result = ctx.vocabulary_learning_service.collect(word, sentence=sentence)
    day = DailyStudy(ctx.fsrs_review_service).today() - timedelta(days=ago)
    with ctx.database.transaction() as db:
        db.execute("UPDATE vocabulary_entries SET created_at=? WHERE id=?", (day.isoformat(), result.entry.id))
    return result


def test_preview_order_limits_reopen_and_local_midnight(ctx):
    service = ctx.fsrs_review_service
    clock = datetime(2026, 7, 7, 15, 58, tzinfo=timezone.utc)
    service._now_provider = lambda: clock
    service.local_timezone = timezone(timedelta(hours=8))
    study = DailyStudy(service)
    settings = AppSettings(fsrs_new_cards_per_day=1)
    old = collect(ctx, "old", 5)
    service.ensure_entry_cards(old.entry.id, old.context.id)
    recent = collect(ctx, "recent")
    fresh = collect(ctx, "fresh", 0)
    for _ in range(2):
        assert study.review(settings)[0] == ReviewState(new=2)
    assert study.review(settings, scope={old.entry.id: old.context.id})[0].done
    assert service.repository.get_card_for_entry(recent.entry.id, "meaning") is None
    state, items = study.review(settings, start=True)
    assert [i.target_word for i in items] == ["recent", "recent"]
    spelling = items[0].card.id
    service.rate(spelling, "again")
    ctx.database.close()
    study = DailyStudy(service)
    state, remaining = study.review(settings, start=True)
    assert state == ReviewState(new=1, rated=1, started=True)
    assert remaining[0].card.id == items[1].card.id
    service.rate(remaining[0].card.id, "easy")
    collect(ctx, "later", 0)
    assert study.review(settings)[0] == ReviewState(rated=2, started=True)
    assert study.week(study.review(settings)[0])[1][1] == 1
    clock += timedelta(minutes=5)
    state, items = study.review(settings, start=True)
    assert items[0].card.id == spelling
    assert state.due == 1 and state.new == 2 and state.rated == 0
    assert {i.entry.id for i in items[1:]} == {fresh.entry.id}
    assert study.week(state)[1][1:3] == [1, 0]


def test_scope_defer_and_odd_card_limit(ctx):
    service = ctx.fsrs_review_service
    now = datetime(2026, 7, 8, 12, tzinfo=timezone.utc)
    service.local_timezone = timezone.utc
    service._now_provider = lambda: now
    study = DailyStudy(service)
    settings = AppSettings(fsrs_review_soft_limit=3)
    old = collect(ctx, "first", 4)
    service.ensure_entry_cards(old.entry.id, old.context.id)
    new = collect(ctx, "second")
    scope = {new.entry.id: new.context.id}
    assert study.review(settings, scope=scope)[0] == ReviewState(new=2)
    _, items = study.review(settings, start=True, scope=scope)
    assert [i.target_word for i in items] == ["second", "second"]
    service.defer(items[0].card.id)
    service.rate(items[1].card.id, "good")
    assert study.review(settings, scope=scope)[0] == ReviewState(rated=1, deferred=1, started=True)
    assert study.review(settings)[0] == ReviewState(new=1, rated=1, deferred=1, started=True)
    now += timedelta(minutes=11)
    ready, queue = study.review(settings, start=True)
    assert ready == ReviewState(new=2, rated=1, started=True)
    assert [i.target_word for i in queue] == ["second", "first"]
    assert ctx.database.connect().execute("SELECT COUNT(*) FROM vocabulary_review_cards").fetchone()[0] == 4


def test_waived_day_real_completion_and_time_are_independent(ctx):
    service = ctx.fsrs_review_service
    service.local_timezone = timezone.utc
    now = datetime(2026, 7, 6, 12, tzinfo=timezone.utc)
    service._now_provider = lambda: now
    study = DailyStudy(service)
    settings = AppSettings()
    repo = ctx.learning_repository
    collect(ctx, "tomorrow", 0)
    state, items = study.review(settings, start=True)
    assert not items and state.action == "无需复习"
    assert study.week(state)[0] == 0
    repo.save_events([LearningEvent("course_lesson_completed", 0, now.replace(tzinfo=None))])
    assert study.week(state)[1][0] == 2
    assert not repo.dashboard(now.date()).checked_in
    now += timedelta(days=1)
    repo.save_events([LearningEvent("typing_activity", 900, now.replace(tzinfo=None))])
    assert repo.dashboard(now.date()).checked_in
    state, _ = study.review(settings)
    assert state.new == 2
    assert study.week(state) == (0, [2, 0, 0, 0, 0, 0, 0])


def test_both_entries_share_cards_and_keyboard_flow(ctx, monkeypatch):
    collect(ctx, "inspect", sentence="Inspect the file, then inspect it again.")
    w = MainWindow(ctx)
    w.settings.vocabulary_auto_enrich = False
    w.resize(1280, 720)
    w.show()
    QTest.qWait(25)
    try:
        h, b, p = w.home_page, w.vocabulary_page, w.fsrs_review_page
        assert h.task_progress.value() == 0
        h.review_task.action_button.click()
        QTest.qWait(20)
        assert w.stack.currentWidget() is p and p.current.card.card_type == "spelling"
        assert "inspect" not in (p.prompt.text() + p.context.text()).lower()
        assert not p.audio.isVisible() and p.context.text().count("___") == 2
        assert p.input.hasFocus()
        QTest.keyClick(p.input, Qt.Key_Space)
        assert p._revealed and p.audio.isVisible()
        played = []
        monkeypatch.setattr(w, "_play_word_from_learning", lambda entry, *_: played.append(entry.display_word))
        p.audio.click()
        assert played == ["inspect"]
        p.rating_buttons[2].click()
        assert p.current.card.card_type == "meaning"
        key = p.current.card.id
        p.tabs.button("words").click()
        QTest.qWait(15)
        assert w.stack.currentWidget() is b and h.review_count == 1
        assert "继续复习" in b.today_review_button.text()
        assert b.table.viewport().height() >= 4 * b.table.rowHeight(0)
        b.show_source.click()
        assert b.sources.isVisible()
        b.today_review_button.click()
        QTest.qWait(25)
        assert p.current.card.id == key and p.tabs.value() == "review"
        assert p.progress.maximum() == 2 and "2 / 2" in p.position.text()
        assert not p.feedback.isVisible() and not p.rating_buttons[0].isVisible()
        QTest.keyClick(p, Qt.Key_Space)
        assert p._revealed and all(b.isVisible() for b in p.rating_buttons)
        p.rating_buttons[0].click()
        assert p.state.done and p.finish.isVisible() and h.task_progress.value() == 1
        assert not b.today_review_button.isEnabled()
        p.finish.click()
        assert w.stack.currentWidget() is b
        assert ctx.database.connect().execute("SELECT COUNT(*) FROM vocabulary_review_logs").fetchone()[0] == 2
        w._switch_page(w.PAGE_HOME)
        assert h.review_task.status.text() == "已完成"
        w.sentence_practice_view.content_preparation_requested.disconnect()
        monkeypatch.setattr(w, "_request_speech_internal", lambda *a, **kw: None)
        monkeypatch.setattr(w, "_present_result", lambda *a, **kw: "back")
        w._start_course_lesson("ai-large-models", "ai-l1-u01-d01", "manual")
        assert w.daily_study.week(p.state)[0] == 0
        v = w.sentence_practice_view
        for _ in range(100):
            if w.stack.currentWidget() is not v:
                break
            QTest.keyClicks(v.input_edit, v.current_sentence.text)
            QTest.keyClick(v.input_edit, Qt.Key_Return)
            QApplication.processEvents()
        assert h.task_progress.value() == 2 and "今日任务全部完成" in h.task_count.text()
        assert not ctx.learning_repository.dashboard(datetime.now().date()).checked_in
    finally:
        w.current_practice_saved = True
        w.close()
        w.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_phrase_space_skip_restart_and_no_new_task_after_completion(ctx):
    collect(ctx, "right away", sentence="Save it right away.")
    service = ctx.fsrs_review_service
    study = DailyStudy(service)
    w = MainWindow(ctx)
    w.show()
    try:
        w.home_page.review_task.action_button.click()
        p = w.fsrs_review_page
        QTest.qWait(15)
        assert "right away" not in p.context.text()
        QTest.keyClicks(p.input, "right ")
        assert p.typed == "right " and not p._revealed
        QTest.keyClicks(p.input, "away")
        assert p._revealed
        p.skip_button.click()
        p.skip_button.click()
        assert p.current is None and not p.state.done
        w._switch_page(w.PAGE_HOME)
        assert "继续复习" in w.home_page.review_task.action_button.text()
        w.home_page.review_task.action_button.click()
        assert len(p.items) == 2
        for _ in range(2):
            p.reveal.click()
            p.rating_buttons[-1].click()
        collect(ctx, "another", ago=0)
        assert study.review(w.settings, start=True)[0].done
        assert p.state.done
        assert ctx.database.connect().execute("SELECT COUNT(*) FROM vocabulary_review_cards").fetchone()[0] == 2
    finally:
        w.close()
        w.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
