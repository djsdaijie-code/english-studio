from __future__ import annotations

import os
from dataclasses import replace
from datetime import date, datetime, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtWidgets import QApplication, QLabel

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.database.manager import DatabaseManager
from english_typing_trainer.database.repositories import HistoryQuery, PracticeRepository, PracticeSetRepository
from english_typing_trainer.models.practice import PracticeSessionRecord
from english_typing_trainer.models.settings import AppSettings
from english_typing_trainer.models.vocabulary import PracticeSet
from english_typing_trainer.services.saved_sentences import SavedSentenceService
from english_typing_trainer.typing_engine.session import TypingSession
from english_typing_trainer.ui.history_page import HistoryPage
from english_typing_trainer.ui.practice_view import PracticeView
from english_typing_trainer.ui.session_detail_dialog import SessionDetailDialog


def test_saved_sentences_have_separate_history_and_share_special_statistics(tmp_path):
    database = DatabaseManager(tmp_path / "practice.db")
    database.initialize()
    practice = PracticeRepository(database.connect)
    now = datetime.now()
    record = PracticeSessionRecord(
        article_id=None, section_id=None, started_at=now - timedelta(seconds=60),
        finished_at=now, active_seconds=60, paused_seconds=0, total_keystrokes=125,
        correct_keystrokes=120, error_keystrokes=5, correct_characters=120,
        wpm=24, cpm=120, accuracy=96, completion_rate=1.0, completed=True,
        practice_type="saved_sentence",
    )
    try:
        with database.transaction() as connection:
            sentence = "Please check the status."
            item = PracticeSet(sentence, "saved_sentence", "dictionary", sentence, 1, {})
            saved = PracticeSetRepository(database.connect).create_set(connection, item, [])
            saved_id = practice.save_session(connection, replace(record, practice_set_id=saved.id))
            practice.save_session(connection, replace(record, practice_type="mixed_review", accuracy=90))
            practice.save_session(connection, replace(record, practice_type="article", accuracy=70))
        rows = practice.list_history(HistoryQuery(practice_type="saved_sentence"))
        assert [row["id"] for row in rows] == [saved_id]
        session, errors = practice.get_session_detail(saved_id)
        overview = practice.aggregate_overview(date.today())
        assert overview["special_practice_sessions"] == 2
        assert overview["special_average_accuracy"] == 93
        assert overview["vocabulary_review_sessions"] == 0
        trend = practice.trend_series(days=7, practice_group="special")
        assert sum(row["active_minutes"] for row in trend) == 2
    finally:
        database.close()

    app = QApplication.instance() or QApplication([])
    page = HistoryPage()
    dialog = SessionDetailDialog(session, errors)
    try:
        combo = page.practice_type_filter
        assert combo.itemData(combo.findText("收藏句子")) == "saved_sentence"
        page.populate_history(rows)
        assert page.table.item(0, 1).text() == "收藏句子"
        assert page.table.item(0, 2).text() == sentence
        labels = [label.text() for label in dialog.findChildren(QLabel)]
        assert "练习类型：收藏句子" in labels
        assert f"句子：{sentence}" in labels
        assert "文章：已删除内容" not in labels
    finally:
        dialog.close()
        page.close()
        app.processEvents()


@pytest.mark.parametrize("text", ["请再试一次。", "请检查 API 配置。"])
def test_saved_sentence_supports_ime_and_preserves_interrupted_history(tmp_path, text):
    app = QApplication.instance() or QApplication([])
    context = build_app_context(data_dir=tmp_path / "data")
    view = PracticeView()
    try:
        saved = SavedSentenceService(context.database)
        saved.save(text, "Try again.")
        item, = saved.list_sentences()
        material = context.special_practice_service.get_material_for_set(item.id)
        assert material.practice_type == "saved_sentence"
        assert material.speed_mode == "chinese" and material.section_text == text
        view.start_practice(material, AppSettings())
        assert view.wpm_title.text() == "字/分钟" and view.section_label.text() == "共 1 句"
        assert view.input_edit.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)
        event = QInputMethodEvent("", [])
        event.setCommitString(text[:2])
        view.input_edit.inputMethodEvent(event)
        app.processEvents()
        assert view.session.snapshot().speed_characters == 2
        context.practice_service.save_interrupted_session(material, view.session, view.session.snapshot())
        practice = PracticeRepository(context.database.connect)
        row, = practice.list_history(HistoryQuery(practice_type="saved_sentence"))
        assert row["practice_type"] == "saved_sentence_chinese" and not row["completed"]
        assert row["practice_set_id"] == item.id
        assert not practice.list_history(HistoryQuery(practice_type="article"))
        assert saved.list_sentences()[0].configuration == {"translation": "Try again."}
    finally:
        view.close()
        app.processEvents()
        context.database.close()


def test_saved_chinese_sentence_shares_history_filter_but_not_english_trends(tmp_path):
    app = QApplication.instance() or QApplication([])
    context = build_app_context(data_dir=tmp_path / "data")
    page = HistoryPage()
    dialog = None
    try:
        saved = SavedSentenceService(context.database)
        saved.save("请检查配置，" * 30 + "API。")
        saved.save("Read the log. " * 10)
        practice = PracticeRepository(context.database.connect)
        for item in saved.list_sentences():
            material = context.special_practice_service.get_material_for_set(item.id)
            session = TypingSession(material.section_text, speed_mode=material.speed_mode)
            for char in material.section_text:
                session.handle_character(char)
            session._active_seconds_accumulator = 60
            context.practice_service.save_completed_session(material, session, session.snapshot())
        rows = practice.list_history(HistoryQuery(practice_type="saved_sentence", valid_only=True))
        assert len(rows) == 2
        english, = [row for row in rows if row["practice_type"] == "saved_sentence"]
        chinese, = [row for row in rows if row["practice_type"] == "saved_sentence_chinese"]
        assert english["wpm"] > 0 and chinese["wpm"] == 0 and chinese["average_wpm"] is None
        assert chinese["cpm"] == 150
        overview = practice.aggregate_overview(date.today())
        assert overview["special_practice_sessions"] == 2
        assert overview["average_wpm"] == english["wpm"]
        for group in ("all", "special"):
            trend = practice.trend_series(days=7, practice_group=group)
            assert sum(row["active_minutes"] for row in trend) == 2
            assert [row["average_wpm"] for row in trend if row["average_wpm"] is not None] == [english["wpm"]]
        assert not practice.trend_series(days=7, practice_group="article")

        combo = page.practice_type_filter
        assert [combo.itemText(i) for i in range(combo.count())].count("收藏句子") == 1
        page.populate_history([chinese, english])
        assert page.table.item(0, 1).text() == page.table.item(1, 1).text() == "收藏句子"
        assert page.table.item(0, 6).text() == "150.0 字/分"
        assert page.table.item(1, 6).text().endswith("WPM")
        dialog = SessionDetailDialog(*practice.get_session_detail(chinese["id"]))
        labels = [label.text() for label in dialog.findChildren(QLabel)]
        assert "练习类型：收藏句子" in labels and "速度：150.0 字/分钟" in labels
        assert not any("WPM" in label or "已删除内容" in label for label in labels)
    finally:
        if dialog is not None:
            dialog.close()
        page.close()
        app.processEvents()
        context.database.close()
