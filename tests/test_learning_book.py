from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.models.vocabulary import VocabularyAttempt
from english_typing_trainer.services.dictionary_provider import DictionaryResult
from english_typing_trainer.services.saved_sentences import SavedSentenceService
from english_typing_trainer.ui.vocabulary_page import VocabularyPage
from english_typing_trainer.ui.word_learning_page import WordLearningPage


@pytest.fixture
def context(tmp_path):
    ctx = build_app_context(data_dir=tmp_path / "data")
    try:
        yield ctx
    finally:
        ctx.database.close()


def test_dictionary_word_is_stored_with_its_example_and_reviewed_locally(context):
    app = QApplication.instance() or QApplication([])
    service = context.vocabulary_learning_service
    dictionary = DictionaryResult(
        "check", "check", "/tʃek/", primary_part_of_speech="verb", payload=[{"word": "check"}]
    )
    example = "Check the log."
    result = service.collect_dictionary_word(
        "check", "检查", example, "检查日志。", dictionary=dictionary, typing_target_count=3
    )
    assert result.entry_created and result.context_created
    assert result.entry.dictionary_payload == dictionary.payload
    assert result.entry.dictionary_status == "ready"
    assert result.context.source_type == "dictionary"
    assert result.context.source_word == "Check"
    assert service.cloze_text(result.context) == "___ the log."
    assert service.list_entries(search="检查")[0]["article_title"] == "随手词典"
    assert SavedSentenceService(context.database).list_sentences() == []
    page = WordLearningPage()
    try:
        page.load(*service.detail(result.entry.id))
        assert page.sentence.text() == example
        assert page.meaning.text() == "检查"
        assert page.explanation.text() == "检查日志。"
        assert page.state.typing_target_count == 3
        page.mode_control.button("sentence_cloze").click()
        assert page.prompt.text() == "___ the log."
    finally:
        app.processEvents()
        page.close()


def test_dictionary_word_keeps_existing_sources_progress_and_manual_meanings(context):
    service = context.vocabulary_learning_service
    result = service.collect("Run", sentence="Run home.", typing_target_count=2)
    entry_id = result.entry.id
    with context.database.transaction() as connection:
        connection.execute(
            "UPDATE vocabulary_contexts SET is_manual=1, contextual_meaning_zh='跑' WHERE id=?",
            (result.context.id,),
        )
    service.record_attempt(VocabularyAttempt(entry_id, "typing", "Run", "Run", True, 100, 800))
    service.set_mastered(entry_id, True)
    _, existing, state = service.detail(entry_id)
    lookup = service.collect_dictionary_word("run", "运行", "Run the app.", "运行应用。")
    duplicate = service.collect_dictionary_word("RUN", "其他", "Run the app.", "另一译文")
    assert not lookup.entry_created and lookup.context_created
    assert not duplicate.entry_created and not duplicate.context_created
    assert duplicate.context.id == lookup.context.id
    assert duplicate.context.example_zh == "运行应用。"
    assert duplicate.context.contextual_meaning_zh == "运行"
    _, contexts, after = service.detail(entry_id)
    assert len(contexts) == 2 and contexts[0] == existing[0]
    assert after == state and after.status == "mastered"
    assert service.list_entries()[0]["meaning_zh"] == "跑"
    assert context.database.connect().execute("SELECT COUNT(*) FROM vocabulary_attempts").fetchone()[0] == 1


def test_dictionary_result_can_be_completed_without_duplicating_or_replacing_sources(context):
    service = context.vocabulary_learning_service
    first = service.collect_dictionary_word("run", example_en="Run again.")
    filled = service.collect_dictionary_word("run", "运行", "Run again.", "再次运行。")
    assert filled.context.id == first.context.id
    assert filled.context.example_zh == "再次运行。"
    assert filled.context.ai_status == "ready"
    article = service.collect("run", sentence="Run home.")
    assert article.context_created and article.context.source_type == "article"
    assert article.context.id != first.context.id
    assert len(service.list_entries()) == 1


def test_late_dictionary_lookup_only_fills_the_existing_pending_word(context):
    service = context.vocabulary_learning_service
    result = DictionaryResult("check", "check", "/tʃek/", primary_part_of_speech="verb",
                              payload=[{"word": "check"}])
    assert not service.fill_dictionary_if_missing("check", result)
    assert not service.list_entries()
    saved = service.collect_dictionary_word("Check", "检查", "Check the log.", "检查日志。")
    service.record_attempt(VocabularyAttempt(saved.entry.id, "typing", "Check", "Check", True, 100, 600))
    before, contexts, state = service.detail(saved.entry.id)
    assert not service.fill_dictionary_if_missing("check", DictionaryResult("other", "other"))
    assert not service.fill_dictionary_if_missing("check", None)
    assert service.repository.get_entry(saved.entry.id) == before
    assert service.fill_dictionary_if_missing("CHECK", result)
    after, new_contexts, new_state = service.detail(saved.entry.id)
    assert new_contexts == contexts and new_state == state
    assert after.phonetic == result.phonetic and after.primary_part_of_speech == "verb"
    assert after.dictionary_payload == result.payload and after.dictionary_status == "ready"
    assert not service.fill_dictionary_if_missing("check", DictionaryResult("check", "check", "/other/"))
    assert service.repository.get_entry(saved.entry.id) == after
    service.delete(saved.entry.id)
    assert not service.fill_dictionary_if_missing("check", result)
    assert not service.list_entries()


def test_dictionary_cloze_keeps_curly_apostrophe_but_accepts_keyboard_input(context):
    app = QApplication.instance() or QApplication([])
    service = context.vocabulary_learning_service
    saved = service.collect_dictionary_word("don't", "不要", "Don’t run.", "不要跑。")
    assert (saved.context.start_offset, saved.context.end_offset) == (0, 5)
    assert saved.context.source_word == "Don’t"
    assert service.cloze_text(saved.context) == "___ run."
    page = WordLearningPage()
    try:
        page.load(*service.detail(saved.entry.id))
        page.mode_control.button("sentence_cloze").click()
        assert page.prompt.text() == "___ run." and page.sentence.text() == "___ run."
        assert "Don’t" not in page.context_combo.currentText() and "don't" not in page.word.text()
        page.mode_control.button("typing").click()
        assert page.sentence.text() == "Don’t run." and page.word.text() == "don't"
        assert "Don’t run." in page.context_combo.currentText()
        page.mode_control.button("sentence_cloze").click()
        attempts = []
        page.attempt_completed.connect(attempts.append)
        for char in "Don't":
            page._key(QKeyEvent(QKeyEvent.Type.KeyPress, 0, Qt.KeyboardModifier.NoModifier, char))
        attempt, = attempts
        assert attempt.is_correct and attempt.accuracy == 100
        assert attempt.expected_answer == "Don’t" and attempt.user_input == "Don't"
        assert not page._matches("don't", "Don’t")
        article = service.collect("don't", sentence="Don't run.")
        page.load(*service.detail(article.entry.id))
        page.context_combo.setCurrentIndex(1)
        assert page.current_context.source_type == "article"
        assert not page._matches("Don't", "Don’t")
    finally:
        app.processEvents()
        page.close()


def test_word_table_refresh_preserves_ids_scroll_and_checkbox_selection(context):
    app = QApplication.instance() or QApplication([])
    page = VocabularyPage(database=context.database)
    page.resize(1024, 580)
    page.show()
    rows = [{"id": n, "display_word": f"word {n}", "status": "new"} for n in range(70)]
    try:
        page.populate_items(rows)
        # Ignore application-wide modifiers left by other Qt shortcut tests.
        flags = QItemSelectionModel.SelectionFlag
        page.table.setCurrentCell(34, 3, flags.ClearAndSelect | flags.Rows)
        app.processEvents()
        assert page.selected_item_ids() == [34]
        page.table.verticalScrollBar().setValue(30)
        assert page.table.verticalScrollBar().value() == 30
        page.populate_items(rows)
        assert page.selected_item_ids() == [34] and page.table.currentColumn() == 3
        page.table.selectionModel().select(page.table.model().index(37, 0), flags.Select | flags.Rows)
        page.show_sentences()
        new_rows = [{"id": 80, "display_word": "new", "status": "new"}, *rows]
        page.populate_items(new_rows)
        page.show_words()
        app.processEvents()
        assert page.selected_item_id() == 34 and page.table.currentRow() == 35
        assert page.selected_item_ids() == [34, 37]
        assert page.table.verticalScrollBar().value() == 30
        page.table.selectAll()
        page.populate_items(new_rows)
        assert page.selected_item_ids() == [80, *range(70)]
        assert page.selected_item_id() == 34
        page.populate_items([{"id": 90, "display_word": "later", "status": "new"}, *new_rows])
        assert page.selected_item_ids() == [80, *range(70)]  # do not select a newly added word
        page.populate_items(rows[:2])
        assert page.selected_item_id() == 0 and page.selected_item_ids() == [0, 1]
        page.populate_items(rows[10:12])
        assert page.selected_item_ids() == [10]  # old selection is gone
        page.table.clearSelection()
        page.populate_items(rows[10:12])
        assert page.selected_item_ids() == []
    finally:
        page.close()
        app.processEvents()


def test_saved_sentence_preserves_material_translation_and_practice_history_on_restore(context):
    sentences = SavedSentenceService(context.database)
    special = context.special_practice_service
    text = "Please check the log,  then tell me what happened to the process."
    translation = "请检查日志，再告诉我进程出了什么问题。"
    with pytest.raises(ValueError):
        sentences.save("  ")
    assert sentences.save(text)
    assert not sentences.save(text, translation)
    assert not sentences.save(text, "另一译文")
    sentence, = sentences.list_sentences()
    assert sentence.title == text.replace("  ", " ")[:42] + "…"
    assert sentence.configuration["translation"] == translation
    material = special.get_material_for_set(sentence.id)
    assert material.practice_type == "saved_sentence"
    assert material.section_text == text and material.source_items == [text]
    assert material.practice_set_id == sentence.id
    assert special.list_saved_sets() == []
    assert context.vocabulary_learning_service.list_entries() == []
    with context.database.transaction() as connection:
        sentences.repository.touch_last_practiced(connection, sentence.id)
    sentences.remove(sentence.id)
    assert not sentences.list_sentences()
    assert sentences.save(text)
    context.database.close()
    restored, = sentences.list_sentences()
    assert restored.id == sentence.id and restored.last_practiced_at is not None
    assert restored.configuration["translation"] == translation
    assert restored.generated_text == text
    assert context.database.connect().execute("PRAGMA foreign_key_check").fetchall() == []


def test_book_tabs_review_and_practice_without_disturbing_word_selection(context, monkeypatch):
    app = QApplication.instance() or QApplication([])
    page = VocabularyPage(database=context.database)
    page.resize(1120, 680)
    page.show()
    try:
        book = page.sentences_page
        page.populate_items([{"id": 7, "display_word": "check", "status": "new"}])
        page.search_input.setText("check")
        page.search_input.setFocus()
        app.processEvents()
        assert page.save_sentence("Check the log.", "检查日志。")
        assert page.save_sentence("Try again.", "再试一次。")
        assert page.current_section() == "words" and page.search_input.hasFocus()
        page.section_control.button("sentences").click()
        app.processEvents()
        assert page.current_section() == "sentences" and book.sentence_list.count() == 2
        assert book.translation.isHidden()
        book.reveal_button.click()
        assert book.translation.isVisible()
        page.refresh_sentences()
        assert book.translation.isVisible()
        book.next_button.click()
        assert book.translation.isHidden() and not book.next_button.isEnabled()
        book.search_input.setText("日志")
        assert book.sentence_list.count() == 1 and book.original.text() == "Check the log."
        book.reveal_button.click()
        assert book.translation.text() == "检查日志。"
        selected = book.current_sentence().id
        requested = []
        page.sentence_practice_requested.connect(requested.append)
        book.practice_button.click()
        QTest.keyClick(book.sentence_list, Qt.Key.Key_Return)
        assert requested == [selected, selected]
        monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
        book.remove_button.click()
        assert book.sentence_list.count() == 0 and not book.practice_button.isEnabled()
        book.search_input.clear()
        assert book.original.text() == "Try again."
        page.show_words()
        assert page.search_input.text() == "check" and page.selected_item_id() == 7
    finally:
        page.close()
        app.processEvents()
