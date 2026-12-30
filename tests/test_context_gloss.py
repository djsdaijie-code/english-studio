from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.context_gloss import part_label
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.study_words import resolve_meaning
from english_typing_trainer.services.word_books import WordBooks
from english_typing_trainer.ui.main_window import MainWindow


@pytest.mark.parametrize("word,sentence,translation,expected", [
    ("cause", "Find the likely cause.", "找到可能的原因。", "原因"),
    ("cause", "Rain can cause delays.", "雨会造成延误。", "造成"),
    ("causes", "What causes this?", "是什么导致了这个问题？", "导致"),
    ("likely", "The most likely cause is heat.", "最可能的原因是过热。", "可能的"),
    ("explain", "Please explain.", "请解释。", "解释"),
    ("any", "Report any errors.", "报告任何错误。", "任何"),
    ("unexpectedly", "It stopped unexpectedly.", "它突然停了。", "突然"),
    ("responding", "The sensor is not responding.", "传感器没有响应。", "响应"),
    ("reduce", "We can reduce costs.", "我们可以降低成本。", "降低"),
    ("bank", "They sat on the bank.", "他们坐在河岸上。", "河岸"),
    ("bank", "She went to the bank.", "她去了银行。", "银行"),
])
def test_gloss_uses_paired_sentence(word, sentence, translation, expected):
    assert resolve_meaning(word, sentence, translation, pos="noun") == expected


def test_annotations_and_saved_sense_take_priority():
    expressions = [{"expression": "look up", "meaning": "查阅"}, {"expression": "Look", "meaning": "看"}]
    assert resolve_meaning("look", expressions=expressions) == "看"
    assert resolve_meaning("look", expressions=expressions, stored="神情") == "神情"
    assert not resolve_meaning("look", expressions=expressions[:1])
    assert part_label("cause", "造成", "noun") == "v."


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    ctx = build_app_context(data_dir=tmp_path, credential_store=MemoryCredentialStore("test"))
    w = MainWindow(ctx)
    w.settings.vocabulary_auto_enrich = False
    monkeypatch.setattr(w, "_request_speech_internal", lambda *args, **kwargs: None)
    w.show()
    try:
        yield w
    finally:
        w.close()
        w.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        ctx.database.close()


def add(w, word, sentence):
    start = sentence.casefold().index(word.casefold())
    result = w.context.vocabulary_learning_service.collect(word, sentence=sentence, start_offset=start)
    with w.context.database.transaction() as db:
        db.execute("UPDATE vocabulary_entries SET primary_part_of_speech='noun', created_at='2020-01-01'")
    return result.context.id


def test_missing_sense_is_not_just_pos_or_a_different_context(window):
    w = window
    first = add(w, "bank", "An unknown bank.")
    second = add(w, "bank", "We left the bank.")
    assert first != second
    with w.context.database.transaction() as db:
        db.execute("UPDATE vocabulary_contexts SET contextual_meaning_zh='银行' WHERE id=?", (first,))
    w._start_fsrs_review()
    p = w.fsrs_review_page
    assert p.source.context_id == second and not p.gloss
    assert p.meaning.text() == "暂无中文释义" and not w._review_gloss_tasks


def test_local_gloss_ui_and_correction_hide_source(window):
    w = window
    add(w, "cause", "Can we find the likely cause?")
    w.settings.review_auto_gloss = True
    w._start_fsrs_review()
    p = w.fsrs_review_page
    assert p.meaning.text().split() == ["n.", "原因"]
    assert not w._review_gloss_tasks
    assert WordBooks(w.context).rows()[0]["meaning_zh"] == "原因"
    QTest.keyClicks(p.input, "casue")
    QTest.keyClick(p.input, Qt.Key_Return)
    assert p.attempt.wrong and "原因" in p.meaning.text()
    assert not any(label.text().startswith("来自") for label in p.findChildren(QLabel))


def test_review_opt_in_refreshes_only_label_and_caches_by_context(window, monkeypatch):
    w = window
    cid = add(w, "otter", "An otter swims.")
    assert not w.settings.review_auto_gloss
    w.settings_page.review_gloss_checkbox.setChecked(True)
    w.settings = w.context.settings_service.save_settings(w.settings_page.build_settings())
    assert w.settings.review_auto_gloss
    tasks = []
    monkeypatch.setattr(w._thread_pool, "start", tasks.append)
    w._start_fsrs_review()
    p = w.fsrs_review_page
    QTest.keyClicks(p.input, "ot")
    w._request_review_gloss(cid)
    assert len(tasks) == 1
    tasks[0].signals.completed.emit(SimpleNamespace(word="otter", meaning_in_context_zh="水獭", part_of_speech="noun"))
    assert "水獭" in p.meaning.text() and p.input.text() == "ot"
    assert p.attempt.copies == 0 and not p.attempt.wrong
    w._start_fsrs_review()
    assert len(tasks) == 1 and p.gloss == "水獭"


def test_late_reply_cannot_replace_manual_sense_or_next_card(window, monkeypatch):
    w = window
    cid = add(w, "otter", "An otter swims.")
    add(w, "cause", "Find the cause.")
    tasks = []
    monkeypatch.setattr(w._thread_pool, "start", tasks.append)
    w.settings.review_auto_gloss = True
    w._start_fsrs_review()
    p = w.fsrs_review_page
    p.skip_button.click()
    with w.context.database.transaction() as db:
        db.execute("UPDATE vocabulary_contexts SET is_manual=1, contextual_meaning_zh='河獭' WHERE id=?", (cid,))
    tasks[0].signals.completed.emit(SimpleNamespace(word="otter", meaning_in_context_zh="水獭", part_of_speech="noun"))
    assert p.word == "cause" and p.gloss == "原因"
    assert w.context.vocabulary_learning_service.repository.get_context(cid).contextual_meaning_zh == "河獭"
