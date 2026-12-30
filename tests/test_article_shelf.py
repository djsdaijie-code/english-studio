from __future__ import annotations

import os
from contextlib import contextmanager

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMenu, QMessageBox

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.study_notebook import NotebookStore, Topic
from english_typing_trainer.services.translation_provider import TranslationResult
from english_typing_trainer.typing_engine.session import TypingSession
from english_typing_trainer.ui.chinese_article_dialog import ChineseArticleDialog
from english_typing_trainer.ui.main_window import MainWindow
from english_typing_trainer.ui.reading_import_dialog import ReadingImportDialog

TEXT = "Walk home. Read a book. Write a letter."


@contextmanager
def running(tmp_path):
    app = QApplication.instance() or QApplication([])
    ctx = build_app_context(data_dir=tmp_path / "isolated", credential_store=MemoryCredentialStore(),
                            tts_credential_store=MemoryCredentialStore())
    window = MainWindow(ctx)
    window.resize(1280, 720)
    window.show()
    app.processEvents()
    try:
        yield window, ctx, window.learning_content_page.catalog, window.learning_content_page.shelf
    finally:
        window.current_practice_saved = True
        window.close()
        app.processEvents()
        ctx.database.close()


def row(catalog, index=0):
    QApplication.processEvents()
    return catalog.rows.itemWidget(catalog.rows.item(index))


def cache(ctx, article):
    for section in ctx.article_library.get_sections(article.id):
        for index, sentence in enumerate(ctx.sentence_service.ensure_for_section(section.id)):
            ctx.translation_service.prepare(sentence, provider="test", model="local")
            ctx.translation_service.complete(sentence.sentence_hash, TranslationResult(f"译文{index}", []),
                                             provider="test", model="local")


@pytest.mark.parametrize("origin", ["txt", "paste"])
def test_independent_progress_after_restart_and_home_shortcuts(tmp_path, origin, monkeypatch):
    source = tmp_path / "walk.txt"
    source.write_text(TEXT, encoding="utf8")
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Save)
    with running(tmp_path) as (w, ctx, a, b):
        library = ctx.article_library
        reader = w.reading_controller.service
        article = (library.import_txt_file(source, 800).article if origin == "txt"
                   else reader.import_article("Walk", TEXT))
        cache(ctx, article)
        w.nav_buttons[w.PAGE_LEARNING_CONTENT].click()
        assert a.isVisible() and a.rows.count() == 1
        row(a).title.click()
        assert b.isVisible()
        b.modes.button("reading").click()
        assert b.translation.text() == "译文0"
        b.resume.click()
        assert w._reading_is_active()
        w.reading_page.next_button.click()
        w.reading_page.next_button.click()
        assert w.reading_page.material.index == 2
        w.reading_page.library_requested.emit()
        assert b.isVisible() and b.current.text() == "Write a letter."
        assert b.before.text() == "Read a book." and b.translation.text() == "译文2"
        b.modes.button("typing").click()
        b.practice.button("continuous").click()
        b.resume.click()
        assert w.practice_view.isVisible()
        QTest.keyClicks(w.practice_view.input_edit, "Walk home. Re")
        assert w.practice_view.session.position == 13
        w._leave_practice_view()
        assert b.isVisible() and "13 /" in b.position.text()
        assert b.current.text() == "Read a book."
        assert b.before.text() == "Walk home." and b.after.text() == "Write a letter."
        w.page_back.click()
        assert a.isVisible() and row(a).resume.text() == "继续跟打"
        assert len(library.list_articles()) == 1

    with running(tmp_path) as (w, ctx, a, b):
        w.home_page.reading_card.action_button.click()
        assert a.isVisible() and a.rows.count() == 1 and row(a).resume.text() == "继续精读"
        row(a).resume.click()
        assert w._reading_is_active() and w.reading_page.material.index == 2
        w.reading_page.library_requested.emit()
        assert a.isVisible() and not b.isVisible()
        w._switch_page(w.PAGE_HOME)
        w.home_page.article_card.action_button.click()
        assert a.filters.value() == "typing"
        row(a).resume.click()
        assert w.practice_view.session.start_position == 13
        w._leave_practice_view()
        row(a).title.click()
        b.restart.click()
        assert w.practice_view.session.start_position == 0
        w._leave_practice_view()
        b.modes.button("reading").click()
        b.restart.click()
        assert w.reading_page.material.index == 0
        assert ctx.practice_service.load_practice_material(article.id).resume_character_index == 13
        assert len(ctx.article_library.list_articles()) == 1
        assert ctx.database.connect().execute("SELECT COUNT(*) FROM practice_sessions").fetchone()[0] == 1


def test_import_confirmation_edit_cancel_and_management(tmp_path, monkeypatch):
    path = tmp_path / "first.txt"
    path.write_text("An unfinished draft.", encoding="utf8")
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a: ([str(path)], ""))
    with running(tmp_path) as (w, ctx, a, b):
        w.nav_buttons[w.PAGE_LEARNING_CONTENT].click()
        monkeypatch.setattr(ReadingImportDialog, "exec", lambda self: QDialog.Rejected)
        a.actions["typing"].click()
        assert not ctx.article_library.list_articles()

        def edit(dialog):
            assert dialog.text_input.toPlainText() == "An unfinished draft."
            dialog.text_input.setPlainText("A short story.\nA second line.")
            dialog.title_input.setText("Edited")
            dialog.next_button.click()
            return dialog.result()

        calls = []
        monkeypatch.setattr(ReadingImportDialog, "exec", edit)
        monkeypatch.setattr(w, "_start_article_proofreading", lambda key, automatic: calls.append(key))
        a.actions["typing"].click()
        article, = ctx.article_library.list_articles()
        assert article.title == "Edited" and article.original_filename == path.name
        assert article.full_text == "A short story.\nA second line."
        assert path.read_text(encoding="utf8") == "An unfinished draft."
        assert b.isVisible() and b.mode == "typing" and calls == [article.id]
        assert w.reading_controller.service.import_article("New name", article.full_text).id == article.id
        second = w.reading_controller.service.import_article("Edited", "Different words.")
        assert second.id != article.id
        w.nav_buttons[w.PAGE_LEARNING_CONTENT].click()
        a.sort.setCurrentIndex(1)
        assert a.rows.count() == 2
        row(a).more.click()
        QApplication.processEvents()
        menu = QApplication.activePopupWidget()
        assert isinstance(menu, QMenu)
        preview = next(x for x in menu.actions() if x.text() == "查看全文")
        QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(preview).center())
        QApplication.processEvents()
        assert w.preview_content.isVisible() and w.preview_content.toPlainText() == second.full_text
        assert w._selected_article_id() == second.id
        monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
        w.delete_action.trigger()
        assert ctx.article_library.get_article(second.id) is None
        assert b.entry.article.id == article.id
        assert ctx.article_library.get_article(article.id).full_text == article.full_text


def test_shelf_read_only_and_chinese_whole_text(tmp_path, monkeypatch):
    with running(tmp_path) as (w, ctx, a, b):
        source = tmp_path / "english.txt"
        source.write_text(TEXT, encoding="utf8")
        article = ctx.article_library.import_txt_file(source, 800).article
        w._show_library()
        connection = ctx.database.connect()
        changes = connection.total_changes
        row(a).title.click()
        b.modes.button("reading").click()
        assert not b.translation.isVisible() and b.current.text() == "Walk home."
        assert connection.total_changes == changes
        assert not list(w.reading_controller.service.recent_bookmarks())
        w.page_back.click()
        text = "春雨轻轻落下。河边的柳树发芽了。"

        def paste(dialog):
            dialog.title_input.setText("春雨")
            dialog.text_input.setPlainText(text)
            dialog._validate_and_accept()
            return dialog.result()

        monkeypatch.setattr(ChineseArticleDialog, "exec", paste)
        a.actions["chinese"].click()
        assert b.mode == "chinese" and not b.modes.isVisible() and not b.practice.isVisible()
        b.resume.click()
        assert w.practice_view.isVisible() and w.practice_view.session.speed_mode == "chinese"
        assert w.practice_view.session.content == text
        w.practice_view._handle_committed_text("春雨")
        w._persist_current_practice()
        w._leave_practice_view()
        assert b.isVisible() and "2 /" in b.position.text()
        b.filters.button("english").click()
        assert b.rows.count() == 1 and b.entry.article.id == article.id
        b.search.setText("春雨")
        assert b.empty.isVisible() and not b.resume.isVisible()
        b.filters.button("all").click()
        assert b.rows.count() == 1 and b.mode == "chinese"
        b.search.clear()
        QApplication.processEvents()
        item = b.rows.item(1)
        QTest.mouseClick(b.rows.viewport(), Qt.LeftButton, pos=b.rows.visualItemRect(item).center())
        assert b.entry.article.id == article.id and b.mode == "typing"
        w.nav_buttons[w.PAGE_LEARNING_CONTENT].click()
        assert a.filters.value() == "all" and a.rows.count() == 2
        a.search.setText("春雨")
        assert a.rows.count() == 1
        row(a).resume.click()
        assert w.practice_view.session.start_position == 2
        w._leave_practice_view()
        w._switch_page(w.PAGE_HOME)
        w.home_page.chinese_typing_card.action_button.click()
        assert a.isVisible() and a.filters.value() == "chinese" and a.rows.count() == 1


def test_paste_preview_and_start_typing_from_reader(tmp_path, monkeypatch):
    with running(tmp_path) as (w, ctx, a, b):
        w._show_library()
        source = tmp_path / "shared.txt"
        source.write_text(TEXT, encoding="utf8")
        article = ctx.article_library.import_txt_file(source, 500).article
        cache(ctx, article)

        def edit(dialog):
            dialog.title_input.setText("Pasted")
            dialog.text_input.setPlainText(TEXT.replace("Read a", "Read   a"))
            dialog.next_button.click()
            assert dialog.result() == QDialog.Rejected
            assert dialog.text_input.toPlainText() == TEXT
            dialog.next_button.click()
            return dialog.result()

        monkeypatch.setattr(ReadingImportDialog, "exec", edit)
        a.actions["reading"].click()
        assert w._reading_is_active() and w.reading_page.material.article.id == article.id
        w.reading_page.next_button.click()
        w.reading_page.typing_button.click()
        assert w.sentence_practice_view.isVisible()
        assert w.current_material.article_id == article.id
        assert w.current_material.resume_character_index == 0
        w._leave_practice_view()
        assert b.isVisible() and b.mode == "typing"
        b.modes.button("reading").click()
        assert b.current.text() == "Read a book."
        assert len(ctx.article_library.list_articles()) == 1


def test_resize_while_in_shelf_keeps_actions_accessible(tmp_path):
    with running(tmp_path) as (w, ctx, a, b):
        for i in range(9):
            w.reading_controller.service.import_article("A long title " * 12 + str(i), f"Number {i}. Keep going.")
        w.resize(1550, 980)
        w._show_library()
        row(a).title.click()
        w.resize(1280, 720)
        QApplication.processEvents()
        assert b.isVisible() and b.rows.count() == 9
        assert b.right.rect().contains(b.resume.mapTo(b.right, b.resume.rect().bottomRight()))
        w.page_back.click()
        first = row(a)
        assert a.rows.horizontalScrollBar().maximum() == 0
        assert a.rows.viewport().rect().contains(first.more.mapTo(a.rows.viewport(), first.more.rect().bottomRight()))
        a.filters.button("typing").click()
        assert a.rows.count() == 9 and row(a).resume.text() == "开始跟打"


def test_legacy_sections_notes_and_collections_stay_attached(tmp_path):
    data = tmp_path / "isolated"
    ctx = build_app_context(data_dir=data, credential_store=MemoryCredentialStore())
    try:
        path = tmp_path / "legacy.txt"
        path.write_text("The park is quiet. " * 12, encoding="utf8")
        key = ctx.article_library.import_txt_file(path, 500).article.id
        article = ctx.article_library.resegment_article(key, 58)
        sections = ctx.article_library.get_sections(key)
        assert len(sections) > 1
        material = ctx.practice_service.load_practice_material(key)
        session = TypingSession(material.section_text)
        for character in material.section_text:
            session.handle_character(character)
        next_part = ctx.practice_service.save_completed_session(material, session, session.snapshot())
        session = TypingSession(next_part.section_text)
        for character in next_part.section_text[:3]:
            session.handle_character(character)
        ctx.practice_service.save_interrupted_session(next_part, session, session.snapshot())
        topic = Topic(f"article:{key}", article.title, str(next_part.section_id), "第 2 段")
        original = NotebookStore(ctx.database).save(topic, None, "quiet")
        ctx.vocabulary_learning_service.collect("quiet", sentence="The park is quiet.", article_id=key,
                                                start_offset=12, end_offset=17)
    finally:
        ctx.database.close()

    with running(tmp_path) as (w, ctx, a, b):
        w.nav_buttons[w.PAGE_LEARNING_CONTENT].click()
        row(a).title.click()
        assert b.bar.value() == sections[1].start_offset + 3
        b.modes.button("reading").click()
        assert b.bar.value() == 0
        b.modes.button("typing").click()
        b.resume.click()
        assert w.current_material.section_id == next_part.section_id
        assert w.current_material.resume_character_index == 3
        assert w.sentence_practice_view.notebook.editor.toPlainText() == "quiet"
        assert NotebookStore(ctx.database).pages(topic.book) == [original]
        conn = ctx.database.connect()
        assert conn.execute("SELECT COUNT(*) FROM practice_sessions WHERE article_id=?", (key,)).fetchone()[0] == 2
        assert conn.execute("SELECT source_sentence FROM vocabulary_contexts WHERE article_id=?",
                            (key,)).fetchone()[0] == "The park is quiet."
