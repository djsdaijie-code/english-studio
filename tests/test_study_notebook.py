from pathlib import Path
import sqlite3

import pytest
from PySide6.QtCore import Qt
from PySide6.QtPdf import QPdfDocument
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.study_notebook import NotebookStore, Topic
from english_typing_trainer.services.study_words import study_words
from english_typing_trainer.ui.main_window import MainWindow
from english_typing_trainer.ui.notebook_pdf import export_book
from english_typing_trainer.ui.paragraph_review import course_translation
from english_typing_trainer.ui.result_dialog import ResultDialog


COURSE = "ai-large-models"
LESSON = "ai-l1-u01-d01"
BOOK = Topic("course:a", "课程一", "lesson:1", "保存原件")


@pytest.fixture()
def context(tmp_path):
    app = QApplication.instance() or QApplication([])
    ctx = build_app_context(data_dir=tmp_path / "data", credential_store=MemoryCredentialStore())
    yield ctx
    ctx.database.close()
    app.processEvents()


@pytest.fixture()
def window(context, monkeypatch):
    win = MainWindow(context)
    win.resize(1280, 720)
    win.settings.vocabulary_auto_enrich = False
    win.show()
    win.sentence_practice_view.content_preparation_requested.disconnect()
    monkeypatch.setattr(win, "_request_speech_internal", lambda *a, **kw: None)
    win._start_course_lesson(COURSE, LESSON, "manual")
    QApplication.processEvents()
    yield win
    win.current_practice_saved = True
    win.close()
    win.deleteLater()
    QApplication.processEvents()


def test_pages_backup_restore_and_conflicts(context, tmp_path):
    store = NotebookStore(context.database)
    assert store.books() == {}
    page = store.save(BOOK, None, "first")
    store.save(BOOK, page, "corrected")
    store.save(BOOK, page, "second window")
    assert [p.text for p in store.pages(BOOK.book)] == ["corrected", "second window"]
    other = Topic("course:b", "课程二", BOOK.lesson, BOOK.subtitle)
    store.save(other, None, "独立草稿")
    service = context.data_management_service
    backup = service.backup_database(tmp_path / "backup")
    store.save(BOOK, None, "later")
    service.restore_database(backup)
    assert [p.text for p in store.pages(BOOK.book)] == ["corrected", "second window"]
    assert store.pages(other.book)[0].text == "独立草稿"


def test_pdf_contains_whole_book_and_continuations(context, tmp_path: Path):
    store = NotebookStore(context.database)
    store.save(BOOK, None, "多次练习\n" + ("draft " * 1600) + "\nEndOne")
    store.save(BOOK, None, "FinalPage")
    path = tmp_path / "book.pdf"
    export_book(path, BOOK.title, store.pages(BOOK.book))
    doc = QPdfDocument()
    doc.load(str(path))
    assert doc.status() == QPdfDocument.Status.Ready
    assert doc.pageCount() > 2
    assert "EndOne" in doc.getAllText(doc.pageCount() - 2).text()
    assert "FinalPage" in doc.getAllText(doc.pageCount() - 1).text()
    doc.close()


def test_drafts_do_not_consume_practice_keys_or_active_time(window):
    view = window.sentence_practice_view
    book = view.notebook
    now = [0.0]
    view.learning._clock = lambda: now[0]
    text = view.current_sentence.text
    QTest.keyClicks(view.input_edit, text[:2])
    now[0] = 1
    QTest.keyClick(view.input_edit, Qt.Key_Tab)
    assert book.editor.hasFocus()
    QTest.keyClicks(book.editor, "draft draft")
    QTest.keyClick(book.editor, Qt.Key_Return)
    saved = QSignalSpy(book.timer.timeout)
    assert saved.wait(3000)
    assert not book.dirty and book.store.pages(book.topic.book)[0].text == "draft draft\n"
    now[0] = 81
    QTest.keyClick(book.editor, Qt.Key_Tab)
    assert view.input_edit.hasFocus() and view.input_edit.toPlainText() == text[:2]
    QTest.keyClicks(view.input_edit, text[2:])
    assert view.current_snapshot().elapsed_active_seconds == 1
    assert view.current_snapshot().error_keystrokes == 0
    QTest.keyClick(view.input_edit, Qt.Key_Tab)
    QTest.keyClicks(book.editor, "more words")
    QTest.keyClick(book.editor, Qt.Key_Return)
    assert view.learning.current_index == 0 and view.translation_scroll.isVisible()
    QTest.keyClick(book.editor, Qt.Key_Tab)
    QTest.keyClick(view.input_edit, Qt.Key_Return)
    assert view.learning.current_index == 1
    assert book.editor.toPlainText() == "draft draft\nmore words\n"


def test_pages_follow_course_and_lesson_and_flush_before_switch(window, monkeypatch):
    book = window.sentence_practice_view.notebook
    db = window.context.database
    initial = book.topic
    book.editor.setPlainText("one")
    book.new.click()
    book.editor.setPlainText("two")
    book.prev.click()
    assert book.editor.toPlainText() == "one"
    book.next.click()
    assert book.editor.toPlainText() == "two"
    book.open_topic(db, Topic(initial.book, initial.title, "another", "第二节"))
    assert not book.editor.toPlainText()
    book.editor.setPlainText("three")
    book.open_topic(db, BOOK)
    assert not book.editor.toPlainText()
    book.editor.setPlainText("四")
    book.open_topic(db, initial)
    assert book.editor.toPlainText() == "two"
    assert len(book.pages) == 3
    book.editor.setPlainText("keep")
    def fail(*_):
        raise sqlite3.OperationalError("busy")
    monkeypatch.setattr(book.store, "save", fail)
    assert not book.open_topic(db, BOOK)
    assert book.dirty and book.editor.toPlainText() == "keep"
    monkeypatch.undo()
    assert book.flush()


def test_word_controls_and_paragraph_retry_do_not_duplicate_attempts(window, monkeypatch):
    view = window.sentence_practice_view
    sounds = []
    monkeypatch.setattr(window, "_request_speech_internal", lambda *args, **kwargs: sounds.append(args))
    QTest.keyClicks(view.input_edit, view.current_sentence.text)
    QApplication.processEvents()
    assert view.note_button.isVisible() and not window.sentence_notes.pending
    assert not view.review.paragraph
    play, star = view.review.buttons[0]
    QTest.mouseClick(play, Qt.LeftButton)
    assert sounds[-1][0] == view.review.words[0].text and sounds[-1][3] is None
    QTest.mouseClick(star, Qt.LeftButton)
    QTest.mouseClick(star, Qt.LeftButton)
    assert star.text() == "★" and not window.vocabulary_quick_access.added_popup.isVisible()
    assert view.input_edit.hasFocus()
    assert window.context.database.connect().execute("SELECT COUNT(*) FROM vocabulary_entries").fetchone()[0] == 1
    view.review_indices = {1}
    QTest.keyClick(view.input_edit, Qt.Key_Return)
    passage = view.current_sentence.text
    QTest.keyClicks(view.input_edit, passage)
    assert view.review.paragraph and not view.review.buttons
    assert not view.translation_body.isVisible() and not view.note_button.isVisible()
    view.whole_translation.click()
    assert view.translation_body.isVisible()
    original = view.session
    attempts = QSignalSpy(view.attempt_completed)
    view.again.click()
    QTest.keyClicks(view.input_edit, passage)
    QTest.keyClick(view.input_edit, Qt.Key_Return)
    assert view.session is original and attempts.count() == 0
    assert view.learning.current_index == 2


def test_saved_only_with_local_senses_and_offsets(context):
    text = "Leave the original file untouched."
    words = study_words(text, translation="原文件保持原样。", core=("original file",))
    assert [w.meaning for w in words if w.highlight] == ["原始的", "未改动的"]
    assert not any(w.highlight for w in study_words(text, context.database, paragraph=True))
    context.vocabulary_learning_service.collect_dictionary_word("freeze", "卡住", "", "")
    text = "It freezes,then I restart."
    words = study_words(text, context.database, paragraph=True)
    assert [w.meaning for w in words if w.highlight] == ["卡住"]
    assert all(text[w.start:w.end] == w.text for w in words)
    with context.database.transaction() as conn:
        conn.execute("UPDATE vocabulary_learning_state SET status='mastered'")
    assert not any(w.highlight for w in study_words(text, context.database, paragraph=True))


def test_standalone_paragraph_shares_pages_and_local_translation(window, monkeypatch):
    ctx = window.context
    window.sentence_practice_view.notebook.editor.setPlainText("from lesson")
    items = ctx.course_capability_service.lesson_items(COURSE, LESSON)
    text = " ".join(item.text for item in items[:2])
    assert course_translation(ctx, (COURSE, LESSON), text)
    assert not course_translation(ctx, (COURSE, LESSON), text + " Another line.")
    monkeypatch.setattr(ctx.course_learning_service, "get_typing_paragraph", lambda *_: text)
    window._start_course_paragraph(COURSE, LESSON)
    QApplication.processEvents()
    view = window.practice_view
    assert view.notebook.editor.toPlainText() == "from lesson"
    QTest.keyClick(view.input_edit, Qt.Key_Tab)
    QTest.keyClicks(view.notebook.editor, " extra")
    QTest.keyClick(view.notebook.editor, Qt.Key_Tab)
    assert view.session.position == 0
    dialogs = []
    def inspect(dialog):
        dialogs.append(dialog.review.review.paragraph)
        dialog.reject()
    monkeypatch.setattr(ResultDialog, "exec", inspect)
    QTest.keyClicks(view.input_edit, text)
    assert dialogs == [True]
