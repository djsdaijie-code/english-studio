import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.models.practice import PracticeMaterial
from english_typing_trainer.models.sentence import ArticleSentence
from english_typing_trainer.services.practice_feedback import mistaken_sentences
from english_typing_trainer.typing_engine.session import TypingSession
from english_typing_trainer.ui.main_window import MainWindow
from english_typing_trainer.ui.result_dialog import ResultDialog


def _type_with_errors(text, positions, mode="english"):
    session = TypingSession(text, speed_mode=mode)
    for position, char in enumerate(text):
        session.handle_character("~" if position in positions else char)
    return session


def test_map_errors_by_sentence_boundaries_even_without_spaces():
    text = "  File oneFile twoFile three"
    sentences = [ArticleSentence(None, None, None, index, phrase, phrase, "hash",
                                 900 + text.index(phrase), 900 + text.index(phrase) + len(phrase))
                 for index, phrase in enumerate(["File one", "File two", "File three"])]
    session = _type_with_errors(text, {10, 11, len(text) - 1})
    assert mistaken_sentences(session, sentences) == ["File two", "File three"]


def test_english_abbreviation_leading_space_duplicate_and_punctuation():
    text = " Dr. Kim chose 2.1. Yes! Yes! No?"
    assert mistaken_sentences(_type_with_errors(text, {0, 7, 19, 21, 25})) == [
        "Dr. Kim chose 2.1.", "Yes!",
    ]
    assert mistaken_sentences(_type_with_errors(text, set())) == []


def test_chinese_sentence_endings_and_quotes():
    text = "看第一句。他说：“学完了！”再见。"
    session = _type_with_errors(text, {8, 9}, "chinese")
    assert mistaken_sentences(session) == ["他说：“学完了！”"]


def test_technical_terms_and_original_retry_groups_remain_intact():
    text = "Open config.json and check example.com now."
    assert mistaken_sentences(_type_with_errors(text, {14})) == [text]
    lines = ["Run. Start the app.", "Check. Read the log."]
    session = _type_with_errors("\n".join(lines), {1})
    assert mistaken_sentences(session, retry_lines=lines) == lines[:1]


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    ctx = build_app_context(data_dir=tmp_path / "data")
    win = MainWindow(ctx)
    win.show()
    app.processEvents()
    seen = []

    def choose(dialog):
        buttons = {b.text(): b for b in dialog.findChildren(QPushButton)}
        label = "再练刚才打错的句子"
        seen.append(label in buttons)
        buttons.get(label, buttons["返回"]).click()
        return dialog.result()

    monkeypatch.setattr(ResultDialog, "exec", choose)
    yield win, seen
    win.current_practice_saved = True
    win.close()
    ctx.database.close()


def test_corrected_errors_redrill_without_duplicate_history(window, tmp_path):
    win, seen = window
    path = tmp_path / "text.txt"
    path.write_text("First. Second. Third.", encoding="utf-8")
    article = win.context.article_library.import_txt_file(path, 500).article
    win._set_practice_mode("continuous")
    win._begin_practice(win.context.practice_service.load_practice_material(article.id))
    editor = win.practice_view.input_edit
    QTest.keyClicks(editor, "Z")
    QTest.keyClick(editor, Qt.Key.Key_Backspace)
    QTest.keyClicks(editor, "First. Second. Zxird.")
    assert seen == [True]
    assert win.current_material.section_text == "First.\nThird."
    win.settings.vocabulary_auto_enrich = False
    win._collect_selected_word("Third", 7, 12)
    conn = win.context.database.connect()
    source = conn.execute("SELECT * FROM vocabulary_contexts").fetchone()
    assert source["source_sentence"] == "Third." and source["start_offset"] == 0
    assert source["article_id"] == article.id and source["article_sentence_id"]
    QTest.keyClicks(editor, "First.")
    QTest.keyClick(editor, Qt.Key.Key_Return)
    QTest.keyClicks(editor, "Third.")
    assert seen == [True, False]
    assert win.learning_content_page.current_section() == "articles"
    assert conn.execute("SELECT COUNT(*) FROM practice_sessions").fetchone()[0] == 1
    assert conn.execute("SELECT error_keystrokes FROM practice_sessions").fetchone()[0] == 3


def test_retry_from_course_lesson_uses_its_original_segments_and_returns_to_day(window):
    win, seen = window
    win._start_course_lesson("ai-large-models", "ai-l1-u01-d01", "review")
    view = win.sentence_practice_view
    sentence = view.sentences[1].text
    session = view.session
    for position, char in enumerate(session.content):
        session.handle_character("~" if position == view.sentences[1].start_offset else char)
    win._handle_course_session_completed(view.current_snapshot())
    assert seen == [True] and win.practice_view.session.content == sentence.strip()
    assert win.current_course_session is None
    win._leave_practice_view()
    assert win.course_page.current_lesson_id == "ai-l1-u01-d01"
    conn = win.context.database.connect()
    assert conn.execute("SELECT COUNT(*) FROM practice_sessions").fetchone()[0] == 0


def test_chinese_retry_preserves_ime_units_and_destination(window):
    win, seen = window
    win._begin_practice(PracticeMaterial(None, "中文", None, 0, 1, "你好。谢谢！", speed_mode="chinese"))
    win.practice_view._handle_committed_text("你好。写谢！")
    assert seen == [True] and win.current_material.section_text == "谢谢！"
    assert win.practice_view.session.speed_mode == "chinese"
    win.practice_view._handle_committed_text("谢谢！")
    assert seen == [True, False]
    assert win.learning_content_page.current_section() == "chinese"
