import json

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.typing_engine.session import TypingSession
from english_typing_trainer.ui.main_window import MainWindow


@pytest.mark.parametrize("finished", [False, True])
def test_save_on_translation_screen_keeps_timing_and_updates_only_completed_comparison(tmp_path, finished):
    app = QApplication.instance() or QApplication([])
    ctx = build_app_context(data_dir=tmp_path / "data")
    window = MainWindow(ctx)
    try:
        window.show()
        source = tmp_path / "test.txt"
        source.write_text("Check." if finished else "Check. Again.", encoding="utf-8")
        article = ctx.article_library.import_txt_file(source, 500).article
        window._set_practice_mode("sentence")
        material = ctx.practice_service.load_practice_material(article.id)
        speeds = []
        for seconds in [1, 2]:
            window._begin_practice(material)
            app.processEvents()
            view = window.sentence_practice_view
            view._auto_read_completed_sentence = lambda: None
            view._auto_translate = False
            moment = [100.0]
            view.learning._clock = lambda: moment[0]
            QTest.keyClicks(view.input_edit, "C")
            moment[0] += seconds
            view._toggle_pause()
            moment[0] += 6
            view._toggle_pause()
            moment[0] += 10
            QTest.keyClicks(view.input_edit, "heck.")
            moment[0] += 24
            window._persist_current_practice()
            conn = ctx.database.connect()
            row = conn.execute("SELECT * FROM practice_sessions ORDER BY id DESC LIMIT 1").fetchone()
            assert bool(row["completed"]) == finished
            assert row["total_elapsed_seconds"] == seconds + 40
            assert row["active_seconds"] == seconds and row["paused_seconds"] == 40
            assert row["learning_seconds"] == 24 and row["idle_seconds"] == 10
            assert row["manual_paused_seconds"] == 6
            cached = conn.execute("SELECT value FROM settings WHERE key LIKE 'practice_feedback_v2.%'").fetchone()
            if finished:
                saved = json.loads(cached[0])
                assert saved["session_id"] == row["id"] and saved["speed"] == row["wpm"]
                speeds.append(saved["speed"])
            else:
                assert cached is None
        assert speeds == ([72, 36] if finished else [])
    finally:
        window.current_practice_saved = True
        window.close()
        ctx.database.close()


def test_switch_to_sentence_mode_skips_only_untyped_trailing_separator(tmp_path):
    ctx = build_app_context(data_dir=tmp_path / "data")
    try:
        source = tmp_path / "sections.txt"
        source.write_text(("abcde. " * 120).strip(), encoding="utf-8")
        article = ctx.article_library.import_txt_file(source, 300).article
        ctx.article_library.resegment_article(article.id, 300)
        service = ctx.practice_service
        original = service.load_practice_material(article.id)
        assert original.section_count > 1 and original.section_text[-1].isspace()
        session = TypingSession(original.section_text)
        for char in original.section_text.rstrip():
            session.handle_character(char)
        service.save_interrupted_session(original, session, session.snapshot())
        assert service.load_practice_material(article.id).resume_character_index == session.position
        resumed = service.load_practice_material(article.id, sentence_mode=True)
        assert resumed.section_index == 1 and resumed.resume_character_index == 0
        conn = ctx.database.connect()
        assert conn.execute("SELECT COUNT(*) FROM sentence_attempts").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM practice_sessions").fetchone()[0] == 1
    finally:
        ctx.database.close()
