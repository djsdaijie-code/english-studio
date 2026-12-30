from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.dictionary_provider import DictionaryResult
from english_typing_trainer.ui.dictionary_card import lookup_segments
from english_typing_trainer.ui.main_window import MainWindow
from english_typing_trainer.ui.result_dialog import ResultDialog


@pytest.fixture()
def window(tmp_path: Path):
    app = QApplication.instance() or QApplication([])
    ctx = build_app_context(data_dir=tmp_path / "data", credential_store=MemoryCredentialStore())
    win = MainWindow(ctx)
    win.show()
    app.processEvents()
    yield win
    win.current_practice_saved = True
    win.close()
    ctx.database.close()


@pytest.mark.parametrize("mode", ["continuous", "sentence", "course"])
def test_lookup_preserves_session_input_and_progress(window, tmp_path, mode, monkeypatch):
    ctx = window.context
    if mode == "course":
        window._start_course_lesson("ai-large-models", "ai-l1-u01-d01", "manual")
    else:
        path = tmp_path / "local.txt"
        path.write_text("Please check my work. Try again.", encoding="utf8")
        article = ctx.article_library.import_txt_file(path, 500).article
        window._set_practice_mode(mode)
        window._begin_practice(ctx.practice_service.load_practice_material(article.id))
    QApplication.processEvents()
    view = window.stack.currentWidget()
    session = view.session
    QTest.keyClicks(view.input_edit, session.content[:3])
    assert session.position == 3
    entered = view.input_edit.toPlainText()
    monkeypatch.setattr(window, "_confirm_leave_practice", lambda: pytest.fail("Unexpected exit"))
    for close in ("button", "escape"):
        window.dictionary_mode_button.click()
        QApplication.processEvents()
        card = window.dictionary_card
        assert window.isVisible() and card.isVisible() and card.input.hasFocus()
        for event in ("audio_finished", "meaning_revealed"):
            window._track_learning_activity(event)
            assert not ctx.learning_time_tracker.active
        assert window.stack.currentWidget() is view
        assert view.session is session and view.input_edit.toPlainText() == entered
        assert not session.is_persisted
        if close == "escape":
            QTest.keyClick(card.input, Qt.Key.Key_Escape)
        else:
            card.back_button.click()
        QApplication.processEvents()
        QApplication.processEvents()
        assert not card.isVisible()
        assert view.input_edit.hasFocus()
        assert view.session is session and session.position == 3
    QTest.keyClicks(view.input_edit, session.content[3:4])
    assert session.position == 4
    assert not ctx.database.connect().execute("SELECT COUNT(*) FROM practice_sessions").fetchone()[0]
    monkeypatch.undo()


def test_collect_from_dictionary_during_course_and_practice_saved_sentence(window, monkeypatch):
    window._start_course_lesson("ai-large-models", "ai-l1-u01-d01", "manual")
    QApplication.processEvents()
    view = window.sentence_practice_view
    session = view.session
    QTest.keyClicks(view.input_edit, session.content[:3])
    window.dictionary_mode_button.click()
    QApplication.processEvents()
    card = window.dictionary_card
    example = "Check the log."
    card.input.setPlainText("check")
    card._word = "check"
    card._parts = lookup_segments("check")
    card._results = ["检查"]
    card._expressions = [{"expression": example, "meaning": "查看日志。"}]
    card._render_quick()
    for _ in range(2):
        card.save_word_button.click()
        assert "已" in card.status.text()
        card.save_sentence_button.click()
        assert "已" in card.status.text()
    conn = window.context.database.connect()
    assert conn.execute("SELECT COUNT(*) FROM vocabulary_entries").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM vocabulary_contexts").fetchone()[0] == 1
    sets = conn.execute("SELECT id,generated_text FROM practice_sets WHERE practice_mode='saved_sentence'").fetchall()
    assert len(sets) == 1 and sets[0]["generated_text"] == example
    assert window.stack.currentWidget() is view and view.session is session
    assert card.isVisible() and session.position == 3 and not session.is_persisted
    QTest.keyClick(card.input, Qt.Key.Key_Escape)
    QApplication.processEvents()
    QApplication.processEvents()
    assert view.input_edit.hasFocus()
    QTest.keyClicks(view.input_edit, session.content[3:4])
    assert session.position == 4
    window._leave_practice_view()
    window._show_vocabulary()
    book = window.vocabulary_page
    assert book.current_section() == "words"
    book.show_sentences()
    sentences = book.sentences_page
    assert not window.vocabulary_quick_access.book_button.isVisible()
    assert sentences.current_sentence().id == sets[0]["id"]
    assert sentences.translation.isHidden()
    sentences.reveal_button.click()
    assert sentences.translation.text() == "查看日志。" and sentences.translation.isVisible()
    sentences.practice_button.click()
    assert window.current_material.practice_type == "saved_sentence"
    assert window.practice_view.session.content == example
    monkeypatch.setattr(ResultDialog, "exec", lambda dialog: 0)
    QTest.keyClicks(window.practice_view.input_edit, example)
    QApplication.processEvents()
    assert window.stack.currentWidget() is book
    assert book.current_section() == "sentences"
    assert sentences.current_sentence().last_practiced_at is not None
    assert conn.execute("SELECT COUNT(*) FROM practice_sessions").fetchone()[0] == 1


def test_retry_dictionary_does_not_regenerate_saved_explanation(window, monkeypatch):
    service = window.context.vocabulary_learning_service
    saved = service.collect_dictionary_word("run", "运行", "Run it.", "运行它。")
    requests = []
    monkeypatch.setattr(window, "_start_vocabulary_enrichment", lambda *a, **kw: requests.append("dictionary"))
    monkeypatch.setattr(window, "_start_word_explanation", lambda *a, **kw: requests.append("explanation"))
    window._retry_current_word_enrichment(saved.entry.id, saved.context.id)
    assert requests == ["dictionary"]
    window.vocabulary_page.show_sentences()
    window._show_vocabulary_added("run", "已收藏")
    window.vocabulary_quick_access.open_button.click()
    assert window.vocabulary_page.current_section() == "words"


def test_pending_dictionary_completion_enriches_only_explicitly_saved_word(window, monkeypatch):
    window._open_dictionary_card()
    card = window.dictionary_card
    service = window.context.vocabulary_learning_service
    monkeypatch.setattr(card, "dictionary_pending", lambda word: True)
    window._save_dictionary_word("run", "运行", "Run it.", "运行它。")
    entry = service.repository.get_by_word("run")
    assert entry.dictionary_status != "ready"
    monkeypatch.setattr(window._thread_pool, "start", lambda *_: pytest.fail("duplicate network request"))
    window._start_vocabulary_enrichment(entry.id, None)
    card.close()
    card.dictionary_ready.emit("check", DictionaryResult("check", "check", "", "", "", [], []))
    assert service.repository.get_by_word("check") is None
    card.dictionary_ready.emit("Run", DictionaryResult("run", "run", "/rʌn/", "", "verb", [], []))
    entry, contexts, _ = service.detail(entry.id)
    assert entry.dictionary_status == "ready" and entry.phonetic == "/rʌn/"
    assert contexts[0].example_en == "Run it." and contexts[0].contextual_meaning_zh == "运行"
    assert not window._pending_saved_words


def test_close_window_invalidates_dictionary_without_reactivation(window):
    window._open_dictionary_card()
    card = window.dictionary_card
    generation = card._generation
    returns = []
    card.return_requested.connect(lambda: returns.append(True))
    window.close()
    QApplication.processEvents()
    assert card._generation > generation and not card.isVisible()
    assert not window.isVisible() and not returns


def test_pin_toggle_retains_actual_keyboard_focus_and_escape_restores_editor(window):
    window._start_course_lesson("ai-large-models", "ai-l1-u01-d01", "manual")
    QApplication.processEvents()
    view = window.sentence_practice_view
    QTest.keyClicks(view.input_edit, view.session.content[:2])
    window.dictionary_mode_button.click()
    QApplication.processEvents()
    card = window.dictionary_card
    for letter in "ab":
        QTest.mouseClick(card.pin_button, Qt.MouseButton.LeftButton)
        QApplication.processEvents()
        assert QApplication.focusWidget() is card.input
        QTest.keyClicks(QApplication.focusWidget(), letter)
    assert card.input.toPlainText() == "ab"
    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Escape)
    QApplication.processEvents()
    QApplication.processEvents()
    assert QApplication.focusWidget() is view.input_edit and view.session.position == 2
