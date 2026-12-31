"""Local-only checks for spelling, per-source senses and pre-upgrade review state."""
import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.adaptive_review import AdaptiveReview, Attempt
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.daily_study import DailyStudy
from english_typing_trainer.services.word_books import WordBooks
from english_typing_trainer.services.word_usage import context_usage, practice_form
from english_typing_trainer.ui.main_window import MainWindow

COMMAND = "Report any differences between the two samples."
ZH = "列出两个样品之间的差异。"


def context(path):
    return build_app_context(data_dir=path, credential_store=MemoryCredentialStore(),
                             tts_credential_store=MemoryCredentialStore())


@pytest.mark.parametrize("form,text,expected", [
    ("Report", COMMAND, "report"), ("Explain", "“Explain this.”", "explain"),
    ("Settings", "Settings are saved.", "settings"), ("Files", "Files are ready.", "files"),
    ("Using", "Using fresh herbs adds flavor.", "using"), ("Report", "Click Report.", "Report"),
    ("Report", "", "Report"), ("Save", "Click Save.", "Save"),
    *((name, name + " works.", name) for name in ("GitHub", "Windows", "API", "I", "English", "OpenAI", "Alice")),
])
def test_case_only_when_ordinary_and_initial(form, text, expected):
    assert practice_form(form, text) == expected


def test_role_depends_on_selected_occurrence_and_respects_manual_edits():
    text = "Report any changes in the report."
    assert context_usage("Report", text, "", dictionary_pos="noun") == ("v.", "报告")
    assert context_usage("report", text, "", offset=text.rindex("report"), dictionary_pos="verb") == ("n.", "报告")
    assert context_usage("Report", COMMAND, ZH, manual=True, stored="汇报差异", context_pos="verb") == ("v.", "汇报差异")
    assert context_usage("Settings", "Settings are saved.", "已保存设置。") == ("n.", "设置")
    assert context_usage("Explain", "Explain the change.", "说明改动。", dictionary_pos="noun") == ("v.", "说明")
    assert context_usage("File", "File a complaint.", "提交投诉。", dictionary_pos="noun") == ("v.", "提交")
    assert context_usage("file", "Read the file.", "阅读文件。", dictionary_pos="verb") == ("n.", "文件")
    assert context_usage("report", "We read a report.", "", stored="报告、列出") == ("n.", "报告")
    assert context_usage("bank", "Walk along the bank.", "沿河岸走。", stored="银行", context_pos="noun") == ("n.", "河岸")
    assert context_usage("cause", "It can cause delays.", "", stored="原因", dictionary_pos="noun") == ("v.", "导致")
    notes = [{"expression": "report", "meaning": "汇报差异"}]
    assert context_usage("Report", COMMAND, ZH, stored="报告", dictionary_pos="noun", expressions=notes) == ("v.", "汇报差异")


def legacy(ctx):
    result = ctx.vocabulary_learning_service.collect_dictionary_word("Report", "报告", COMMAND, ZH)
    with ctx.database.transaction() as db:
        db.execute("""UPDATE vocabulary_entries SET display_word='Report', primary_part_of_speech='noun',
                      created_at='2020-01-01' WHERE id=?""", (result.entry.id,))
        db.execute("UPDATE vocabulary_contexts SET contextual_part_of_speech='noun' WHERE id=?", (result.context.id,))
    return result


def snapshots(ctx):
    db = ctx.database.connect()
    names = [r[0] for r in db.execute("""SELECT name FROM sqlite_master WHERE type='table'
            AND (name LIKE 'vocabulary_%' OR name='adaptive_word_reviews')""")]
    return {name: list(map(tuple, db.execute(f'SELECT * FROM "{name}" ORDER BY rowid'))) for name in names}


def test_legacy_projection_preserves_all_cards_logs_and_unfinished_progress(tmp_path):
    ctx = context(tmp_path)
    try:
        result = legacy(ctx)
        vocab = ctx.vocabulary_learning_service
        eid = result.entry.id
        other = vocab.collect("report", sentence="Read a report.", start_offset=7)
        assert other.entry.id == eid
        mastered = vocab.collect("Explain", sentence="Explain your decision.")
        assert mastered.entry.display_word == "explain"
        vocab.set_mastered(mastered.entry.id, True)
        fsrs = ctx.fsrs_review_service
        cards = [i.card.id for i in fsrs.build_today_queue().items]
        assert len(cards) == 2
        fsrs.rate(cards[0], "good")
        daily = DailyStudy(fsrs)
        AdaptiveReview(daily).save(Attempt(daily.today().isoformat(), eid, 4, stage=4, hints=2, helped=True,
                                           seed=81, card_id=cards[1]))
        original = snapshots(ctx)
        ctx.database.close()
        ctx = context(tmp_path)
        books = WordBooks(ctx)
        assert books.by_id[mastered.entry.id]["status"] == "mastered"
        assert set(books.by_id[eid]["books"]) == {"daily", "other"}
        for book, pos, gloss, cid in [("daily", "v.", "报告、列出", result.context.id),
                                      ("other", "n.", "报告", other.context.id)]:
            row = books.rows(book, query="report")[0]
            assert (row["display_word"], row["primary_part_of_speech"], row["meaning_zh"]) == ("report", pos, gloss)
            items = ctx.fsrs_review_service.load_items(cards, {eid: cid})
            assert all(i.target_word == "report" and i.context.id == cid for i in items)
        restored = AdaptiveReview(DailyStudy(ctx.fsrs_review_service)).begin(items[1], [eid])
        assert (restored.stage, restored.hints, restored.helped, restored.seed) == (4, 2, True, 81)
        assert original == snapshots(ctx)
    finally:
        ctx.database.close()


def test_new_collection_keeps_surface_and_manual_override(tmp_path):
    ctx = context(tmp_path)
    try:
        service = ctx.vocabulary_learning_service
        first = service.collect("Report", sentence=COMMAND)
        assert first.entry.display_word == "report" and first.context.source_word == "Report"
        assert first.context.source_sentence == COMMAND
        assert not service.collect("report", sentence=COMMAND).context_created
        assert WordBooks(ctx).rows()[0]["meaning_zh"] == "报告、列出"
        with ctx.database.transaction() as db:
            db.execute("""UPDATE vocabulary_contexts SET is_manual=1, contextual_part_of_speech='verb',
                          contextual_meaning_zh='向同事汇报' WHERE id=?""", (first.context.id,))
        assert WordBooks(ctx).rows()[0]["meaning_zh"] == "向同事汇报"
    finally:
        ctx.database.close()


def test_book_preview_dictionary_and_free_practice_use_selected_source(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    ctx = context(tmp_path)
    result = legacy(ctx)
    second = ctx.vocabulary_learning_service.collect("report", sentence="Read the report.", start_offset=9)
    w = MainWindow(ctx)
    w.settings.vocabulary_auto_enrich = False
    monkeypatch.setattr(w, "_request_speech_internal", lambda *a, **kw: None)
    w.show()
    try:
        w._review_section("words")
        w.vocabulary_page.shelf.select("daily")
        w._refresh_vocabulary_page()
        book = w.vocabulary_page
        book.table.selectRow(0)
        assert [book.table.item(0, i).text() for i in (0, 3, 4)] == ["report", "报告、列出", "v."]
        if not book.show_source.isChecked():
            book.show_source.click()
        assert "v. 报告、列出" in book.sources.combo.currentText()
        book.sources.combo.setCurrentIndex(1)
        assert "n. 报告" in book.sources.combo.currentText()
        assert second.context.source_sentence in book.sources.text.toPlainText()
        w._open_word_learning(result.entry.id)
        page = w.word_learning_page
        assert page.word.text() == page.prompt.text() == page._expected() == "report"
        assert page.meaning.text() == "报告、列出" and page.sentence.text() == COMMAND
        page.mode_control.button("sentence_cloze").click()
        assert page.prompt.text().startswith("___ any") and page._expected() == "report"
        w._open_dictionary_card()
        card = w.dictionary_card
        card.sync_books(w.books)
        for key, pos, gloss in [("other", "n.", "报告"), ("daily", "v.", "报告、列出")]:
            card._preview_entry(w.books.rows(key)[0])
            assert card.quick._display_args[:3] == ("report", gloss, pos)
        card.hide()
    finally:
        w.close()
        w.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        ctx.database.close()


@pytest.mark.parametrize("stage", [1, 2, 3, 4, 5])
def test_old_word_all_stages_and_scoring(tmp_path, monkeypatch, stage):
    app = QApplication.instance() or QApplication([])
    ctx = context(tmp_path)
    result = legacy(ctx)
    w = MainWindow(ctx)
    w.settings.vocabulary_auto_enrich = False
    monkeypatch.setattr(w, "_request_speech_internal", lambda *a, **kw: None)
    w.show()
    try:
        adaptive = AdaptiveReview(w.daily_study)
        adaptive.save(Attempt(w.daily_study.today().isoformat(), result.entry.id, stage, stage=stage, seed=7))
        w._start_fsrs_review()
        p = w.fsrs_review_page
        QTest.qWait(25)
        assert p.attempt.stage == stage
        assert (p.word, p.pos, p.gloss) == ("report", "v.", "报告、列出")
        assert p.sentence == COMMAND and p.zh == ZH
        if stage == 1:
            assert p.prompt.text() == p.input.placeholderText() == "report"
            assert p.meaning.text().split() == ["v.", "报告、列出"]
            assert ">Report</b>" in p.context.text()
        if stage == 4:
            assert p.input.prefix == "r" and "Report" not in p.context.text()
        if stage in (2, 3):
            answer = "report" if stage == 2 else "报告、列出"
            assert "Report" not in p.answers and p.answers.count(answer) == 1
            p.options[p.answers.index(answer)].click()
        else:
            for _ in range(3 if stage == 1 else 1):
                QTest.keyClicks(p.input, "eport" if stage == 4 else "report")
                QTest.keyClick(p.input, Qt.Key_Return)
        db = ctx.database.connect()
        assert list(map(tuple, db.execute("SELECT rating FROM vocabulary_review_logs"))) == [("good",)]
    finally:
        w.close()
        w.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        ctx.database.close()
