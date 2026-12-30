from datetime import datetime, timedelta, timezone
import json

import pytest
from PySide6.QtCore import Qt, QEvent
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.models.settings import AppSettings
from english_typing_trainer.services.adaptive_review import AdaptiveReview, Attempt, ReviewExpired
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.daily_study import DailyStudy
from english_typing_trainer.services.fsrs_review import FsrsReviewService
from english_typing_trainer.ui.main_window import MainWindow


def context(path):
    return build_app_context(data_dir=path, credential_store=MemoryCredentialStore("test"))


def collect(ctx):
    entry = ctx.vocabulary_learning_service.collect_dictionary_word(
        "reduce", "减少，降低", "I want to reduce costs.", "我想降低成本。").entry
    with ctx.database.transaction() as db:
        db.execute("UPDATE vocabulary_entries SET created_at='2020-01-01'")
    return entry.id


@pytest.fixture
def review(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    ctx = context(tmp_path)
    entry = collect(ctx)
    w = MainWindow(ctx)
    w.settings.vocabulary_auto_enrich = False
    w.resize(1280, 720)
    spoken = []
    monkeypatch.setattr(w, "_request_speech_internal", lambda word, *a, **k: spoken.append(word))
    w.show()
    try:
        def start(level):
            adaptive = AdaptiveReview(w.daily_study)
            adaptive.save(Attempt(w.daily_study.today().isoformat(), entry, level, stage=level, seed=7))
            w._start_fsrs_review()
            QTest.qWait(25)
            return w.fsrs_review_page
        yield w, start, spoken
    finally:
        w.close()
        w.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        ctx.database.close()


def enter(page, value):
    QTest.keyClicks(page.input, value)
    QTest.keyClick(page.input, Qt.Key_Return)


def results(page):
    conn = page.adaptive.db.connect()
    return list(map(tuple, conn.execute("""SELECT l.rating, a.next_level FROM vocabulary_review_logs l
        JOIN vocabulary_review_cards c ON l.vocabulary_review_card_id=c.id
        JOIN adaptive_word_reviews a ON a.entry_id=c.vocabulary_entry_id AND a.rating=l.rating""")))


def test_copy_three_and_restart(review):
    w, start, spoken = review
    p = start(1)
    assert spoken == ["reduce"] and p.translation.text() == "我想降低成本。"
    enter(p, "reduce")
    w._start_fsrs_review()
    assert p.attempt.copies == 1 and not results(p)
    enter(p, "reduce")
    enter(p, "reduce")
    assert results(p) == [("good", 1)] and p.state.done
    assert w.daily_study.review(w.settings, extra=True)[0].available == 0


@pytest.mark.parametrize("level", [2, 3])
def test_choice_keyboard_and_click(review, level):
    w, start, spoken = review
    p = start(level)
    choices = p.answers.copy()
    assert len(set(choices)) == 4
    w._start_fsrs_review()
    assert choices == p.answers
    if level == 2:
        QTest.keyClick(p, Qt.Key_Space)
        assert spoken == ["reduce"] * 3
        QTest.keyClicks(p, "abcd"[choices.index(p.word)])
    else:
        assert p.gloss not in p.meaning.text()
        QTest.mouseClick(p.options[choices.index(p.gloss)], Qt.LeftButton)
    assert results(p) == [("good", level)]


def test_wrong_choice_correction_not_three_ratings(review):
    w, start, spoken = review
    p = start(3)
    p.options[(p.answers.index(p.gloss)+1) % 4].click()
    assert p.attempt.wrong and p.prompt.text() == "reduce" and spoken == ["reduce"]
    enter(p, "reduce")
    w._start_fsrs_review()
    assert p.attempt.copies == 1 and p.attempt.wrong
    enter(p, "reduce")
    assert not results(p)
    enter(p, "reduce")
    assert results(p) == [("again", 2)]
    assert p.state.rated == 1 and p.state.done
    w._start_fsrs_review()
    assert p.current is None


def test_spelling_hint_and_reopen(review):
    w, start, spoken = review
    p = start(5)
    assert p.prompt.text() == p.gloss and p.example.isHidden()
    assert not p.input.slots and p.word not in p.input.placeholderText()
    QTest.keyClick(p.input, Qt.Key_Space)
    assert spoken == ["reduce"] * 2
    p.help_button.click()
    assert p.input.prefix == "r" and "reduce" not in p.context.text()
    assert "______" in p.context.text()
    p.letter.click()
    w._start_fsrs_review()
    assert p.input.prefix == "re" and p.attempt.helped
    enter(p, "duce")
    assert results(p) == [("hard", 4)]


@pytest.mark.parametrize("level", [4, 5])
def test_spelling_correct(review, level):
    _, start, _ = review
    p = start(level)
    enter(p, "educe" if level == 4 else "reduce")
    assert results(p) == [("good", level)]


def test_postponed_word_does_not_immediately_return_in_extra_review(review):
    w, start, _ = review
    p = start(1)
    w._start_fsrs_review()
    p.defer_button.click()
    assert p.state.deferred == 1
    assert not w.daily_study.review(w.settings, extra=True)[0].available


def test_failed_audio_cannot_grade_an_unheard_word_wrong(review):
    _, start, _ = review
    p = start(2)
    p.set_state("loading")
    assert not any(button.isEnabled() for button in p.options)
    p._choose(0)
    assert not p.attempt.wrong and not results(p)
    p.set_state("playing")
    assert all(button.isEnabled() for button in p.options)
    p = start(5)
    p.set_state("error")
    enter(p, "cut")
    assert p.attempt.stage == 4 and p.attempt.helped
    enter(p, "aise")
    assert not p.attempt.wrong and p.input.prefix == "re"


def test_missing_audio_and_meaning(review):
    _, start, _ = review
    p = start(2)
    p.set_state("error")
    assert p.attempt.fallback and p.attempt.stage == 1 and p.input.isVisible()
    p = start(5)
    p.gloss = ""
    p._select_stage()
    assert p.attempt.stage == 1 and p.attempt.outcome() == ("hard", 5, 0)


def test_consecutive_reviews_across_databases(tmp_path):
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    settings = AppSettings()
    ctx = context(tmp_path)
    entry = collect(ctx)
    ctx.database.close()
    for count, level in enumerate([1, 1, 2, 2, 3, 3, 4, 4, 5], 1):
        ctx = context(tmp_path)
        daily = DailyStudy(FsrsReviewService(ctx.database, now_provider=lambda: now))
        adaptive = AdaptiveReview(daily)
        state, (item,) = daily.review(settings, start=True)
        assert state.available == 1
        a = adaptive.begin(item, [entry])
        assert a.stage == level
        adaptive.save(a)
        adaptive.finish(item, a)
        with pytest.raises(ReviewExpired):
            adaptive.finish(item, a)
        assert daily.review(settings)[0].done
        db = ctx.database.connect()
        assert db.execute("SELECT count(*) FROM vocabulary_review_logs").fetchone()[0] == count
        assert db.execute("SELECT count(*) FROM vocabulary_review_cards").fetchone()[0] == 2
        due = db.execute("SELECT min(due_at_utc) FROM vocabulary_review_cards").fetchone()[0]
        now = max(now, datetime.fromisoformat(due)) + timedelta(days=1)
        ctx.database.close()


def test_legacy_pair_and_midnight(tmp_path):
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    ctx = context(tmp_path)
    entry = collect(ctx)
    daily = DailyStudy(FsrsReviewService(ctx.database, now_provider=lambda: now))
    service = AdaptiveReview(daily)
    settings = AppSettings()
    _, (item,) = daily.review(settings, start=True)
    with ctx.database.transaction() as db:
        plan = [[i, True] for i, in db.execute("SELECT id FROM vocabulary_review_cards ORDER BY id")]
        db.execute("UPDATE study_review_days SET plan=?", (json.dumps(plan),))
    assert len(plan) == 2 and daily.review(settings)[0].new == 1
    a = service.begin(item, [entry])
    service.save(a)
    daily.fsrs.rate(plan[1][0], "good")
    assert daily.review(settings)[0].rated == 1 and daily.review(settings)[0].done
    now += timedelta(days=1)
    with pytest.raises(ReviewExpired):
        service.finish(item, a)
    assert daily.review(settings)[0].available == 1
    ctx.database.close()
