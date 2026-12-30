"""Offline end-to-end tests for one-at-a-time, source-specific star glosses."""
import json
import os
from time import monotonic

import pytest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.word_explanation_provider import WordExplanationResult
from english_typing_trainer.ui.main_window import MainWindow

DAY = ("ai-large-models", "ai-l1-u01-d01")


@pytest.fixture()
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    ctx = build_app_context(data_dir=tmp_path, credential_store=MemoryCredentialStore("test"))
    w = MainWindow(ctx)
    w.settings.vocabulary_auto_enrich = True
    v = w.sentence_practice_view
    v.content_preparation_requested.disconnect()
    v.notes.store.set_option("auto_explain", False)
    monkeypatch.setattr(w, "_request_speech_internal", lambda *a, **kw: None)
    monkeypatch.setattr(w, "_start_vocabulary_enrichment", lambda *a, **kw: None)
    monkeypatch.setattr(w, "_present_result", lambda *a, **kw: "back")
    w.show()
    try:
        yield w
    finally:
        w.current_practice_saved = True
        w.close()
        w.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        ctx.database.close()


def study(w, index=3):
    w._start_course_lesson(*DAY, "review")
    v = w.sentence_practice_view
    QTest.qWait(20)
    for i in range(index + 1):
        QTest.keyClicks(v.input_edit, v.current_sentence.text)
        if i < index:
            QTest.keyClick(v.input_edit, Qt.Key_Return)
    QTest.qWait(20)
    return v.review


def star(review, i=1):
    QTest.mouseClick(review.buttons[i][1], Qt.LeftButton)
    QApplication.processEvents()
    return review.words[i].context_id


def refresh(review, i=1, *, button=False):
    if button:
        QTest.mouseClick(review.buttons[i][1], Qt.RightButton)
    else:
        QTest.mouseClick(review, Qt.RightButton, pos=review.word_gloss_boxes[i][1].center())
    menu = QApplication.activePopupWidget()
    assert isinstance(menu, QMenu)
    action = menu.actions()[0]
    assert action.text() == "重新获取释义"
    action.trigger()
    menu.close()
    QApplication.processEvents()


def reply(word="generating", meaning="生成"):
    return WordExplanationResult(word, word, "verb", meaning, "本句指生成回答。", "", "", "")


def test_star_round_trip_with_real_provider_and_mock_transport(window, monkeypatch):
    w = window
    calls = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self):
            from dataclasses import asdict
            message = {"content": json.dumps(asdict(reply()))}
            return json.dumps({"choices": [{"message": message}]}).encode()

    def transport(request, timeout):
        body = json.loads(request.data)
        calls.append(json.loads(body["messages"][1]["content"]))
        return Response()

    monkeypatch.setattr("urllib.request.urlopen", transport)
    review = study(w)
    v = w.sentence_practice_view
    before = v.input_edit.toPlainText()
    assert review.words[1].text == "generating" and not calls
    cid = star(review)
    until = monotonic() + 3
    while w._review_gloss_tasks and monotonic() < until:
        QTest.qWait(15)
    assert len(calls) == 1 and calls[0]["word"] == "generating"
    assert calls[0]["source_sentence"] == "Stop generating the response."
    assert calls[0]["dictionary_definitions"] == []
    assert review.word_gloss_boxes[1][0] == "生成"
    assert v.input_edit.toPlainText() == before and v.input_edit.hasFocus()
    repo = w.context.vocabulary_learning_service.repository
    assert repo.get_context(cid).source_sentence == ""  # courses store stable references only
    assert repo.get_context(cid).ai_status == "ready"
    assert w.books.rows()[0]["meaning_zh"] == "生成"
    review.refresh_saved()
    assert review.word_gloss_boxes[1][0] == "生成"
    assert len(calls) == 1 and not w._review_gloss_tasks


def test_old_star_on_return_only_and_no_duplicate_or_late_result(window, monkeypatch):
    w = window
    jobs = []
    monkeypatch.setattr(w._thread_pool, "start", jobs.append)
    w.settings.vocabulary_auto_enrich = False
    review = study(w)
    cid = star(review)
    assert cid and not jobs
    v = w.sentence_practice_view
    for _ in range(2):
        QTest.keyClick(v.input_edit, Qt.Key_Return)
        QTest.keyClicks(v.input_edit, v.current_sentence.text)
    w.settings.vocabulary_auto_enrich = True
    review = study(w)
    review.refresh_saved()
    assert len(jobs) == 1 and review.word_gloss_boxes[1][0] == "查询中…"
    v = w.sentence_practice_view
    QTest.keyClick(v.input_edit, Qt.Key_Return)
    QTest.keyClicks(v.input_edit, v.current_sentence.text)
    next_text = v.input_edit.toPlainText()
    jobs[0].signals.completed.emit(reply())
    assert not review.word_gloss_boxes and v.input_edit.toPlainText() == next_text
    assert w.context.vocabulary_learning_service.repository.get_context(cid).contextual_meaning_zh == "生成"
    QTest.keyClick(v.input_edit, Qt.Key_Return)
    QTest.keyClicks(v.input_edit, v.current_sentence.text)
    assert study(w).word_gloss_boxes[1][0] == "生成"
    assert len(jobs) == 1


def test_right_click_refresh_keeps_phrase_and_old_value_on_failure(window, monkeypatch):
    w = window
    jobs = []
    monkeypatch.setattr(w._thread_pool, "start", jobs.append)
    review = study(w, 0)
    cid = star(review, 2)
    assert review.word_gloss_boxes[2][0] == "新的" and not jobs
    refresh(review, 2, button=True)
    assert len(jobs) == 1
    jobs.pop().signals.completed.emit(reply("new", "新建的"))
    assert review.word_gloss_boxes[2][0] == "新建的"
    assert review.groups[-1][2].meaning == "新对话"
    refresh(review, 2)
    jobs.pop().signals.failed.emit("offline")
    assert review.word_gloss_boxes[2][0] == "新建的"
    refresh(review, 2)
    jobs.pop().signals.completed.emit(reply("other", "错误"))
    assert review.word_gloss_boxes[2][0] == "新建的"
    assert w.context.vocabulary_learning_service.repository.get_context(cid).contextual_meaning_zh == "新建的"
    assert len(w.books.rows()) == 1


def test_manual_change_beats_late_reply_and_refresh(window, monkeypatch):
    w = window
    jobs = []
    monkeypatch.setattr(w._thread_pool, "start", jobs.append)
    review = study(w)
    cid = star(review)
    with w.context.database.transaction() as db:
        db.execute("UPDATE vocabulary_contexts SET is_manual=1, contextual_meaning_zh='正在生成' WHERE id=?", (cid,))
    jobs.pop().signals.completed.emit(reply())
    review.refresh_saved()
    refresh(review)
    assert not jobs and review.word_gloss_boxes[1][0] == "正在生成"


def test_book_menu_targets_the_selected_sentence_and_protects_other_senses(window, monkeypatch):
    w = window
    jobs = []
    monkeypatch.setattr(w._thread_pool, "start", jobs.append)
    service = w.context.vocabulary_learning_service
    first = service.collect("bank", sentence="The bank approved it.", start_offset=4)
    second = service.collect("bank", sentence="The bank was muddy.", start_offset=4)
    assert first.context.id != second.context.id
    w._show_vocabulary()
    w._refresh_vocabulary_page()
    QTest.qWait(20)
    page = w.vocabulary_page
    point = page.table.visualItemRect(page.table.item(0, 0)).center()
    page.table.customContextMenuRequested.emit(point)
    menu = QApplication.activePopupWidget()
    assert isinstance(menu, QMenu)
    assert len([a for a in menu.actions() if not a.isSeparator()]) == 2
    action = next(a for a in menu.actions() if "muddy" in a.text())
    action.trigger()
    menu.close()
    assert len(jobs) == 1
    jobs[0].signals.completed.emit(reply("bank", "河岸"))
    assert service.source_context(second.context.id).contextual_meaning_zh == "河岸"
    assert not service.source_context(first.context.id).contextual_meaning_zh


def test_missing_key_and_retry_do_not_lose_the_star(window, monkeypatch):
    w = window
    jobs = []
    monkeypatch.setattr(w._thread_pool, "start", jobs.append)
    w.context.credential_store = MemoryCredentialStore()
    review = study(w)
    cid = star(review)
    assert cid and not jobs and review.word_gloss_boxes[1][0] == "未配置"
    w.context.credential_store = MemoryCredentialStore("test")
    refresh(review)
    jobs.pop().signals.failed.emit("timeout")
    assert review.word_gloss_boxes[1][0] == "右键重试"
    review.refresh_saved()
    assert not jobs
    refresh(review)
    jobs.pop().signals.completed.emit(reply())
    assert review.word_gloss_boxes[1][0] == "生成"
    assert review.buttons[1][1].text() == "★"


def test_default_settings_is_local_without_network(window, monkeypatch):
    w = window
    jobs = []
    monkeypatch.setattr(w._thread_pool, "start", jobs.append)
    review = w.sentence_practice_view.review
    review.display("Restore default settings.", w.context.database, translation="恢复默认设置。")
    review.mark_saved("default")
    assert review.word_gloss_boxes[1][0] == "默认的"
    assert review.groups[-1][2].meaning == "默认设置"
    assert not jobs
