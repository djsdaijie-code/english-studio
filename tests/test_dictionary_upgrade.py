"""Exercise the floating window through real Qt events, local cache and the review database."""
import json
from datetime import timedelta

import pytest
from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.daily_study import DailyStudy
from english_typing_trainer.services.dictionary_provider import DictionaryResult, WORD_LOOKUP_VERSION
from english_typing_trainer.services.translation_provider import TranslationResult
from english_typing_trainer.ui.dictionary_card import DictionaryCard, lookup_segments
from english_typing_trainer.ui.main_window import MainWindow


def settle():
    for _ in range(5):
        QApplication.processEvents()


def cache(ctx, part, meaning, pairs=None):
    ctx.translation_service.prepare(part, provider="local", model="test")
    ctx.translation_service.complete(part.sentence_hash, TranslationResult(meaning, pairs or []),
                                     provider="local", model="test")


@pytest.fixture()
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    ctx = build_app_context(data_dir=tmp_path / "data", credential_store=MemoryCredentialStore(),
                            tts_credential_store=MemoryCredentialStore())
    win = MainWindow(ctx)
    win.settings.vocabulary_auto_enrich = False
    win.sentence_practice_view.content_preparation_requested.disconnect()
    monkeypatch.setattr(win, "_request_speech_internal", lambda *a, **k: None)
    win.show()
    win.activateWindow()
    settle()
    assert QTest.qWaitForWindowActive(win, 1500)
    QTest.keyClick(win, Qt.Key_D, Qt.ControlModifier)
    settle()
    d = win.dictionary_card
    assert d.isVisible() and d.input.hasFocus() and win.isVisible()
    d.pool = type("NoRequests", (), {"start": lambda *a: pytest.fail("unexpected network task")})()
    d._dictionary_cache["fresh"] = DictionaryResult("fresh", "fresh", "/freʃ/", "", "adjective")
    cache(ctx, lookup_segments("fresh", namespace=WORD_LOOKUP_VERSION)[0], "清新的", [
        {"expression": "The bread is fresh.", "meaning": "面包很新鲜。"},
        {"expression": "a fresh start", "meaning": "重新开始"}])
    yield win
    win.current_practice_saved = True
    win.close()
    win.deleteLater()
    app.sendPostedEvents(None, QEvent.DeferredDelete)
    ctx.database.close()


def test_shelf_selection_membership_and_fsrs_no_duplicate(window):
    d, ctx = window.dictionary_card, window.context
    d.close()
    article = window.reading_controller.service.import_article("Demo", "Fresh air helps. We walked home.")
    page = window.learning_content_page
    window.nav_buttons[window.PAGE_LEARNING_CONTENT].click()
    page.show_detail(article.id, "reading")
    settle()
    label = page.shelf.current
    assert label.isVisible()
    label.setText("The air is fresh.")
    page.shelf.translation.setText("空气很清新。")
    point = QPoint(label.fontMetrics().horizontalAdvance("The air is fr"), label.height() // 2)
    QTest.mouseDClick(label, Qt.LeftButton, pos=point)
    QTest.mouseRelease(label, Qt.LeftButton, pos=point)
    settle()
    assert label.selectedText().strip() == "fresh" and d.isVisible()
    assert d.quick.example == label.text() and d.quick.example_zh == "空气很清新。"
    assert "清新的" in d.quick.meaning.text()
    d.more_button.click()
    assert d.quick.details.isVisible() and "重新开始" in d.quick.details.text()
    d.save_word_button.click()
    assert d.master_button.isVisible() and not d.save_word_button.isVisible()
    assert "日常生词" in d.membership.text()
    d.save_sentence_button.click()
    assert label.text() in d.saved_sentences()
    service = ctx.fsrs_review_service
    study = DailyStudy(service)
    assert study.review(window.settings)[0].new == 0
    now = service._now_provider()
    service._now_provider = lambda: now + timedelta(days=1)
    state, items = study.review(window.settings, start=True)
    assert state.new == 1 and len(items) == 1
    service.rate(items[0].card.id, "good")

    def cards():
        return [tuple(row) for row in ctx.database.connect().execute("SELECT * FROM vocabulary_review_cards ORDER BY id")]

    before = cards()
    assert len(before) == 2
    d.lookup()
    d.save_word_button.click()
    assert not d.save_word_button.isVisible()
    d.master_button.click()
    assert d.relearn.isVisible()
    d.undo_bar.undo.click()
    assert d.master_button.isVisible()
    assert cards() == before  # duplicate save and undo must not reschedule either card
    d.triangle.click()
    d.drawer.search.setText("fres")
    assert d.drawer.list.count() == 1
    d.drawer.list.setCurrentRow(0)
    assert d.quick.example_zh == "空气很清新。"
    d.master_button.click()
    d.drawer.tabs.button("mastered").click()
    assert d.drawer.list.count() == 1
    d.relearn.click()
    assert d.drawer.list.count() == 0
    # Explicit relearning advances the due date only, retaining both adaptive states.
    after = cards()
    assert [r[:4] for r in after] == [r[:4] for r in before]
    for old, new in zip(before, after):
        previous, current = json.loads(old[4]), json.loads(new[4])
        assert current.pop("due") <= previous.pop("due")
        assert current == previous


def test_double_click_inside_typing_keeps_progress_and_focus(window):
    d = window.dictionary_card
    d.close()
    article = window.context.article_library.import_pasted_english(
        "Sample", "Go outside. The air is fresh.").article
    window._set_practice_mode("continuous")
    window._begin_practice(window.context.practice_service.load_practice_material(article.id))
    view = window.practice_view
    view.set_translation_hints([(0, 11, "去外面。"), (12, 29, "空气很清新。")], visible=True)
    settle()
    QTest.keyClicks(view.input_edit, "Go")
    browser = view.text_browser
    cursor = browser.textCursor()
    cursor.setPosition(browser.toPlainText().index("fresh") + 2)
    where = browser.cursorRect(cursor).center()
    QTest.mouseDClick(browser.viewport(), Qt.LeftButton, pos=where)
    QTest.mouseRelease(browser.viewport(), Qt.LeftButton, pos=where)
    settle()
    assert d.isVisible() and d.query.hasFocus()
    assert d.quick.example == "The air is fresh." and d.quick.example_zh == "空气很清新。"
    assert not d._entry() and view.session.position == 2
    QTest.keyClick(d.query, Qt.Key_Escape)
    settle()
    assert view.input_edit.hasFocus() and view.input_edit.toPlainText() == "Go"
    assert view.session.position == 2


def test_remember_modes_bounds_and_recent_across_reopen(window):
    d = window.dictionary_card
    d.query.setPlainText("fresh")
    assert not d._recent
    QTest.keyClick(d.query, Qt.Key_Return)
    d.lookup()
    assert d._recent == ["fresh"]
    screen = d.screen().availableGeometry()
    d.setGeometry(screen.right()-463, screen.top()+14, 450, min(487, screen.height()-30))
    remember = d.geometry()
    d.triangle.click()
    assert d.geometry().right() == remember.right() and d.x() < remember.left()
    d.drawer.collapse.click()
    assert d.geometry() == remember
    d.mode.setCurrentIndex(1)
    assert d.width() > remember.width()
    d.mode.setCurrentIndex(0)
    assert d.geometry() == remember
    d.close()
    other = DictionaryCard(d.context, d.pool, window)
    other._dictionary_cache.update(d._dictionary_cache)
    other.show()
    settle()
    try:
        assert other.geometry() == remember
        QTest.mouseClick(other.input.viewport(), Qt.LeftButton)
        settle()
        assert other.history.isVisible() and other.history.count() == 1
        pt = other.history.visualItemRect(other.history.item(0)).center()
        QTest.mouseClick(other.history.viewport(), Qt.LeftButton, pos=pt)
        assert other._word == "fresh" and "清新的" in other.quick.toPlainText()
        other.query.clear()
        QTest.mouseClick(other.input.viewport(), Qt.LeftButton)
        other.clear_history.click()
        assert not other._recent and not other.prefs.contains("recent")
        other.prefs.setValue("quick", QRect(-5000, -5000, 5000, 5000))
        other.position_for()
        assert screen.contains(other.geometry())
    finally:
        other.close()


def test_bilingual_scroll_translation_and_reading(window, monkeypatch):
    d = window.dictionary_card
    calls = []

    def speak(text, speed, controls, ref):
        window._active_speech_control = controls
        calls.append((text, speed))

    monkeypatch.setattr(window, "_request_speech_internal", speak)
    d.mode.setCurrentIndex(1)
    lines = [f"Take a fresh look at chapter {i}." for i in range(1, 26)]
    translations = [f"重新读读第 {i} 章。" for i in range(1, 26)]
    for line, zh in zip(lines, translations):
        cache(d.context, lookup_segments(line)[0], zh)
    d.parallel.editor.setPlainText(" ".join(lines))
    assert not d.parallel.rows
    QTest.keyClick(d.input, Qt.Key_Return, Qt.ControlModifier)
    settle()
    rows = d.parallel.rows
    assert len(rows) == 25 and d._results == translations
    d.speech_controls.set_speed(0.8)
    d.read_button.click()
    assert calls == [(lines[0], 0.8)]
    for i in range(25):
        window._dictionary_media_status(QMediaPlayer.EndOfMedia)
        settle()
    assert calls == [(text, 0.8) for text in lines] and d._reading is None
    d.parallel.highlight(15, follow=True)
    bar = d.parallel.scroll.verticalScrollBar()
    pos = bar.value()
    assert 0 < pos < bar.maximum()
    _, left, right, star = rows[15]
    star.click()
    assert star.text() == "★" and left.text() in d.saved_sentences()
    assert right.text() == translations[15]
    pt = QPoint(left.fontMetrics().horizontalAdvance("Take a fr"), 20)
    QTest.mouseDClick(left, Qt.LeftButton, pos=pt)
    QTest.mouseRelease(left, Qt.LeftButton, pos=pt)
    settle()
    assert not d.mode.currentIndex() and d.quick.example_zh == translations[15]
    d.quick.play.click()
    d.quick.sentence_audio.click()
    assert calls[-2:] == [("fresh", 0.8), (lines[15], 0.8)]
    QTest.keyClick(d.input, Qt.Key_Escape)
    settle()
    assert d.mode.currentIndex() and d.parallel.active == 15
    assert bar.value() == pos and d._results == translations
    d.read_button.click()
    d.read_button.click()
    assert d._reading is None
    d.close()
    window._dictionary_media_status(QMediaPlayer.EndOfMedia)
    settle()
    assert len(calls) == 28
