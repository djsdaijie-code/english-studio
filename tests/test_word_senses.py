"""One spelling, independent FSRS schedules. Use fresh data directories only."""
import shutil
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QPushButton

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.models.settings import AppSettings
from english_typing_trainer.services.adaptive_review import AdaptiveReview, ReviewExpired
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.daily_study import BookScope, DailyStudy
from english_typing_trainer.services.study_words import study_words
from english_typing_trainer.services.word_books import WordBooks
from english_typing_trainer.ui.main_window import MainWindow


def context(path):
    return build_app_context(data_dir=path, credential_store=MemoryCredentialStore(),
                             tts_credential_store=MemoryCredentialStore())


@pytest.fixture()
def ctx(tmp_path):
    instance = context(tmp_path / "db")
    yield instance
    instance.database.close()


def clock(ctx):
    now = [datetime.now(timezone.utc) + timedelta(days=3)]
    ctx.fsrs_review_service._now_provider = lambda: now[0]
    return now


def sample(ctx):
    collect = ctx.vocabulary_learning_service.collect_dictionary_word
    file = collect("Save", "保存", "Save the file.", "保存文件。")
    ctx.fsrs_review_service.ensure_entry_cards(file.entry.id, file.context.id)
    money = collect("Save", "节省", "Save some money.", "节省一些钱。")
    life = collect("Save", "挽救", "Save his life.", "挽救他的生命。")
    return file, money, life


def snapshot(ctx):
    db = ctx.database.connect()
    names = [r[0] for r in db.execute("""SELECT name FROM sqlite_master WHERE type='table'
        AND (name LIKE 'vocabulary_%' OR name='adaptive_word_reviews')""")]
    return {n: list(map(tuple, db.execute(f"SELECT * FROM {n} ORDER BY rowid"))) for n in names}


def test_old_snapshot_preserves_cards_and_marks_only_their_original_sense(ctx, tmp_path):
    file, money, life = sample(ctx)
    fs = ctx.fsrs_review_service
    fs.rate(fs.repository.get_card_for_entry(file.entry.id, "meaning").id, "good")
    # Recreate a 2.14.1 DB with an old whole-word mark and no auxiliary tables.
    with ctx.database.transaction() as db:
        db.execute("UPDATE vocabulary_learning_state SET status='mastered'")
        for view in ("all_word_cards", "all_word_logs"):
            db.execute(f"DROP VIEW IF EXISTS temp.{view}")
        for table in ("word_sense_marks", "sense_review_logs", "sense_review_cards"):
            db.execute(f"DROP TABLE IF EXISTS {table}")
    original = snapshot(ctx)
    copy = ctx.database.backup_to(tmp_path / "backup", "legacy")
    path = tmp_path / "copy"
    path.mkdir()
    shutil.copyfile(copy, path / ctx.database.db_path.name)
    for _ in range(2):
        clone = context(path)
        try:
            clock(clone)
            r, = WordBooks(clone).rows()
            assert r["display_word"] == "save" and r["sense_count"] == 3
            assert [(s.sample.pos, s.sample.meaning, s.status) for s in r["senses"]] == [
                ("v.", "保存", "已掌握"), ("v.", "节省", "待学习"), ("v.", "挽救", "待学习")]
            assert r["senses"][0].reviewed and not r["senses"][1].reviewed
            study = DailyStudy(clone.fsrs_review_service)
            assert study.review(AppSettings())[0].available == 1
            _, (item,) = study.review(AppSettings(), start=True)
            assert item.context.id == money.context.id and item.card.id < 0
            assert snapshot(clone) == original
        finally:
            clone.database.close()
    assert snapshot(ctx) == original


def test_shared_spelling_not_reset_by_new_meanings_or_wrong_answers(ctx):
    now = clock(ctx)
    fs = ctx.fsrs_review_service
    study = DailyStudy(fs)
    review = AdaptiveReview(study)
    settings = AppSettings()
    add = ctx.vocabulary_learning_service.collect_dictionary_word
    first = add("Save", "保存", "Save the file.")
    _, (initial,) = study.review(settings, start=True)
    attempt = review.begin(initial, [first.entry.id])
    attempt.stage = attempt.level = 5
    review.save(attempt)
    review.finish(initial, attempt)
    spell_id = fs.repository.get_card_for_entry(first.entry.id, "spelling").id
    spelling = fs.repository.get_card(spell_id)
    add("Save", "保存", "Save some money.")
    add("Save", "保存", "Save his life.")
    assert study.review(settings)[0].rated == 1 and study.review(settings)[0].done
    cards = []
    for expected, wrong in [("节省", True), ("挽救", False), ("保存", False)]:
        now[0] += timedelta(days=1)
        state, (item,) = study.review(settings, start=True)
        assert state.available == 1 and item.sense_review
        assert WordBooks(ctx).sense_for[item.context.id].sample.meaning == expected
        a = review.begin(item, [first.entry.id])
        assert a.level == 5 and a.stage == 3 and a.meaning_only
        a.wrong = wrong
        review.save(a)
        assert review.begin(item, [first.entry.id]) == a
        review.finish(item, a)
        with pytest.raises(ReviewExpired):
            review.finish(item, a)
        assert fs.repository.get_card(spell_id) == spelling
        assert all(fs.repository.get_card(c.id) == c for c in cards)
        cards.append(fs.repository.get_card(item.card.id))
        assert study.review(settings, start=True)[1] == []
        assert study.review(settings, start=True, extra=True)[1] == []
        assert study.review(settings)[0].rated == 1
    assert len({c.due_at_utc for c in cards}) == 3
    db = ctx.database.connect()
    assert [tuple(t) for t in db.execute("SELECT rating,next_level FROM adaptive_word_reviews ORDER BY day")] == [
        ("good",5), ("again",5), ("good",5), ("good",5)]
    assert db.execute("SELECT count(*) FROM all_word_cards").fetchone()[0] == 4
    assert db.execute("SELECT count(*) FROM all_word_logs").fetchone()[0] == 4
    now[0] += timedelta(days=1)
    _, (item,) = study.review(settings, start=True)
    assert item.card.id == spell_id
    assert review.begin(item, [first.entry.id]).stage == 5
    fs.suspend_entry(first.entry.id)
    assert study.review(settings)[0].done
    fs.suspend_entry(first.entry.id, False)
    assert study.review(settings)[0].available == 1


def test_cross_course_same_sense_and_scoped_sources(ctx, monkeypatch):
    clock(ctx)
    vocab = ctx.vocabulary_learning_service
    fs = ctx.fsrs_review_service
    study = DailyStudy(fs)
    settings = AppSettings()
    refs = []
    sentences = {}
    for i, course in enumerate(ctx.course_repository.list_courses()[:2]):
        lesson = course.levels[0].units[0].lessons[0]
        ref = ctx.course_capability_service.lesson_items(course.course_id, lesson.lesson_id)[0].ref
        refs.append(ref)
        sentences[ref.item_stable_key] = SimpleNamespace(lesson_id=lesson.lesson_id,
            english=["Save the file.", "Save the document."][i], chinese="保存。")
        saved = vocab.collect("Save", content_ref=ref)
        with ctx.database.transaction() as db:
            db.execute("UPDATE vocabulary_contexts SET contextual_meaning_zh=? WHERE id=?",
                       (("保存", "存储")[i], saved.context.id))
    monkeypatch.setattr(ctx.course_repository, "get_sentence_by_stable_key", sentences.get)
    fs.set_context_resolver(lambda c: sentences[c.item_stable_key].english)
    money = vocab.collect_dictionary_word("Save", "节省", "Save some money.")
    books = WordBooks(ctx)
    row, = books.rows()
    assert row["sense_count"] == 2 and len(row["books"]) == 3
    scope = BookScope(books.rows("course:" + refs[1].course_stable_key))
    _, (item,) = study.review(settings, scope=scope, start=True)
    assert item.context.id == saved.context.id and item.context.source_sentence == "Save the document."
    assert study.review(settings)[0].available == 1
    assert study.review(settings, scope=BookScope(books.rows("daily")))[0].available == 0
    books.set_sense_mastered(saved.context.id, True)
    books = WordBooks(ctx)
    assert len(books.rows(status="active")) == len(books.rows(status="mastered")) == 1
    for ref in refs:
        assert not books.rows("course:" + ref.course_stable_key, status="active")
    assert not books.sense_for[money.context.id].mastered
    books.set_sense_mastered(saved.context.id, False)
    assert not WordBooks(ctx).rows(status="mastered")
    assert ctx.database.connect().execute("SELECT count(*) FROM all_word_cards").fetchone()[0] == 2


def test_completed_meaning_does_not_hide_later_example(ctx, tmp_path):
    now = clock(ctx)
    add = ctx.vocabulary_learning_service.collect_dictionary_word
    old = add("Save", "保存", "Save the file.")
    WordBooks(ctx).set_mastered([old.entry.id], True)
    other = add("Save", "节省", "Save time.")
    books = WordBooks(ctx)
    assert books.sense_for[old.context.id].mastered and not books.sense_for[other.context.id].mastered
    assert len(books.rows(status="active")) == 1
    books.set_sense_mastered(other.context.id, True)
    new = add("Save", "挽救", "Save his life.")
    assert [s.mastered for s in WordBooks(ctx).rows()[0]["senses"]] == [True, True, False]
    study = DailyStudy(ctx.fsrs_review_service)
    _, (item,) = study.review(AppSettings(), start=True)
    assert item.context.id == new.context.id
    adaptive = AdaptiveReview(study)
    attempt = adaptive.begin(item, [item.entry.id])
    adaptive.save(attempt)
    adaptive.finish(item, attempt)
    ctx.database.close()
    other_ctx = context(tmp_path / "db")
    try:
        other_ctx.fsrs_review_service._now_provider = lambda: now[0]
        assert DailyStudy(other_ctx.fsrs_review_service).review(AppSettings())[0].rated == 1
        saved = WordBooks(other_ctx)
        assert [s.status for s in saved.rows()[0]["senses"]] == ["已掌握", "已掌握", "复习中"]
        saved.set_sense_mastered(other.context.id, False)
        assert [s.mastered for s in WordBooks(other_ctx).rows()[0]["senses"]] == [True, False, False]
    finally:
        other_ctx.database.close()


def test_inline_star_matches_sentence_and_not_just_headword(ctx):
    first = ctx.vocabulary_learning_service.collect("Save", sentence="Save the file.")
    assert not study_words("Save his life.", ctx.database)[0].here
    other = ctx.vocabulary_learning_service.collect("Save", sentence="Save his life.")
    WordBooks(ctx).set_sense_mastered(first.context.id, True)
    assert study_words("Save the file.", ctx.database)[0].mastered
    current = study_words("Save his life.", ctx.database)[0]
    assert current.here and not current.mastered and current.context_id == other.context.id


def test_pending_correction_survives_switch_and_midnight(ctx):
    now = clock(ctx)
    file, money, _ = sample(ctx)
    WordBooks(ctx).set_sense_mastered(file.context.id, True)
    daily = DailyStudy(ctx.fsrs_review_service)
    adaptive = AdaptiveReview(daily)
    _, (item,) = daily.review(AppSettings(), start=True)
    a = adaptive.begin(item, [file.entry.id])
    a.wrong = True
    adaptive.save(a)
    for extra in (True, False):
        if not extra:
            now[0] += timedelta(days=1)
        _, (question,) = daily.review(AppSettings(), start=True, extra=extra)
        assert question.context.id == money.context.id
        restored = adaptive.begin(question, [file.entry.id])
        assert restored.wrong and restored.seed == a.seed and restored.meaning_only


def test_dictionary_drawer_selects_one_meaning_and_restores_it(ctx, monkeypatch):
    app = QApplication.instance() or QApplication([])
    file, money, life = sample(ctx)
    w = MainWindow(ctx)
    w.settings.vocabulary_auto_enrich = False
    monkeypatch.setattr(w, "_request_speech_internal", lambda *a, **kw: None)
    w.show()
    try:
        w._open_dictionary_card()
        d = w.dictionary_card
        if d.drawer.isHidden():
            d.triangle.click()
        app.processEvents()
        assert d.drawer.list.count() == 1
        item = d.drawer.list.itemWidget(d.drawer.list.item(0))
        actions = item.senses.menu().actions()
        assert len(actions) == 3
        actions[1].trigger()
        assert d.quick._display_args[:3] == ("save", "节省", "v.")
        d.master_button.click()
        app.processEvents()
        assert [s.mastered for s in WordBooks(ctx).rows()[0]["senses"]] == [False, True, False]
        d.relearn.click()
        app.processEvents()
        assert not WordBooks(ctx).rows(status="mastered")
        d.hide()
    finally:
        w.close()
        w.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)


def test_live_book_and_context_quiz(ctx, monkeypatch):
    app = QApplication.instance() or QApplication([])
    clock(ctx)
    file, money, life = sample(ctx)
    books = WordBooks(ctx)
    books.set_sense_mastered(file.context.id, True)
    w = MainWindow(ctx)
    w.settings.vocabulary_auto_enrich = False
    monkeypatch.setattr(w, "_request_speech_internal", lambda *a, **kw: None)
    w.resize(1280, 800)
    w.show()
    try:
        w._review_section("words")
        w._refresh_vocabulary_page()
        app.processEvents()
        v = w.vocabulary_page
        assert v.table.rowCount() == 1
        v.table.cellWidget(0, 9).click()
        app.processEvents()
        assert v.sense_panel.isVisible()
        buttons = v.sense_panel.area.widget().findChildren(QPushButton)
        next(b for b in buttons if b.accessibleName() == "标为已掌握 v. 节省").click()
        app.processEvents()
        assert WordBooks(ctx).sense_for[money.context.id].mastered
        v.undo_bar.undo.click()
        app.processEvents()
        assert not WordBooks(ctx).sense_for[money.context.id].mastered
        w._refresh_home_tasks()
        assert w.home_page.review_count == 1 and w.special_practice_page.today_review_button.isEnabled()
        w._start_fsrs_review()
        p = w.fsrs_review_page
        app.processEvents()
        assert p.attempt.stage == 3 and p.word == "save" and p.gloss == "节省"
        assert p.context.isVisible() and "some money." in p.context.text()
        assert not p.translation.isVisible() and not p.translation.text()
        assert len(set(p.answers)) == 4 and not {"挽救", "保存"}.intersection(p.answers)
        p._choose(next(i for i, answer in enumerate(p.answers) if answer != p.gloss))
        assert p.attempt.wrong and p.translation.isVisible() and "1 / 1" in p.counter.text()
        p.input.setText("save")
        p._submit()
        app.processEvents()
        w._refresh_home_tasks()
        assert w.home_page.review_count == 0 and not w.special_practice_page.today_review_button.isEnabled()
    finally:
        w.close()
        w.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)
