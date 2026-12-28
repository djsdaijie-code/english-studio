import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.translation_provider import TranslationResult, TranslationProviderError
from english_typing_trainer.services.dictionary_provider import (
    DictionaryResult, FreeDictionaryProvider, WORD_LOOKUP_PROMPT, WORD_LOOKUP_VERSION,
)
from english_typing_trainer.ui.dictionary_card import DictionaryCard, lookup_segments


class Pool:
    def __init__(self):
        self.tasks = []

    def start(self, task):
        self.tasks.append(task)

    def finish(self):
        while self.tasks:
            self.tasks.pop(0).run()


@pytest.fixture
def card(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    context = build_app_context(tmp_path, credential_store=MemoryCredentialStore(), tts_credential_store=MemoryCredentialStore())
    context.credential_store.set("mock-key-not-real")
    class Provider:
        name = "deepseek"
        calls = []
        prompts = []
        def __init__(self, key, model, **_kwargs):
            if not key:
                raise TranslationProviderError("missing_key", "尚未配置 DeepSeek API Key。")
            self.model = model
            self.prompts.append(_kwargs.get("system_prompt"))
        def translate(self, text, **_kwargs):
            self.calls.append(text)
            return TranslationResult("译文：" + text, [])
    monkeypatch.setattr("english_typing_trainer.ui.dictionary_card.DeepSeekTranslationProvider", Provider)
    monkeypatch.setattr(FreeDictionaryProvider, "lookup", lambda _, word: DictionaryResult(word, word))
    pool = Pool()
    widget = DictionaryCard(context, pool)
    widget.show()
    app.processEvents()
    yield widget, pool, Provider, context
    pool.finish()
    widget.hide()
    widget.deleteLater()
    app.processEvents()
    context.database.close()


def test_segments_bounded_and_do_not_create_articles(card):
    widget, pool, provider, context = card
    parts = lookup_segments(("This is a long paragraph. " * 80) + "\nAnother paragraph.")
    assert all(len(p.text) <= 600 for p in parts)
    assert len({p.sentence_hash for p in parts}) > 1
    widget.mode.setCurrentIndex(1)
    widget.input.setPlainText("First sentence.\nSecond sentence.")
    widget.lookup()
    pool.finish()
    assert "First sentence." in widget.output.toPlainText()
    assert "Second sentence." in widget.output.toPlainText()
    assert context.database.connect().execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 0


@pytest.mark.parametrize("text", ["", " " * 10, "x" * 20001])
def test_empty_and_oversized_input_rejected(text):
    with pytest.raises(ValueError):
        lookup_segments(text)


def test_cache_avoids_second_provider_call(card):
    widget, pool, provider, _context = card
    widget.input.setPlainText("This is useful.")
    widget.lookup()
    pool.finish()
    widget.lookup()
    pool.finish()
    assert provider.calls == ["This is useful."]


def test_stale_response_cannot_replace_new_query(card):
    widget, pool, provider, _context = card
    widget.input.setPlainText("Old sentence.")
    widget.lookup()
    widget.input.setPlainText("New sentence.")
    widget.lookup()
    pool.finish()
    assert widget.output.toPlainText() == "译文：New sentence."


def test_phonetic_and_translation_independent(card, monkeypatch):
    widget, pool, _provider, context = card
    monkeypatch.setattr("english_typing_trainer.ui.dictionary_card.FreeDictionaryProvider.lookup", lambda *_: DictionaryResult("you", "you", "/juː/"))
    context.credential_store.delete()
    widget.input.setPlainText("you")
    widget.lookup()
    pool.finish()
    assert widget.phonetic.text() == "/juː/"
    assert "尚未配置" in widget.status.text()


@pytest.mark.parametrize("has_key", [False, True])
def test_repeated_enter_shares_pending_dictionary_when_translation_is_done(card, has_key):
    widget, pool, provider, ctx = card
    if not has_key:
        ctx.credential_store.delete()
    widget.input.setPlainText("write")
    QTest.keyClick(widget.input, Qt.Key.Key_Return)
    if has_key:
        pool.tasks.pop(1).run()
        assert "译文：write" in widget.output.toPlainText()
    for _ in range(2):
        QTest.keyClick(widget.input, Qt.Key.Key_Return)
    assert len(pool.tasks) == 1
    assert widget.dictionary_pending("WRITE")
    pool.finish()
    assert not widget.dictionary_pending("write")
    assert widget.dictionary_result.word == "write"
    assert provider.calls == (["write"] if has_key else [])


@pytest.mark.parametrize("threaded", [False, True])
def test_explicit_resubmit_receives_inflight_result_once(card, threaded):
    widget, pool, provider, _ = card
    if threaded:
        widget.pool = QThreadPool()
    for word in ("write", "writes", "write"):
        widget.input.setPlainText(word)
        widget.lookup()
    if threaded:
        assert widget.pool.waitForDone(5000)
        QApplication.processEvents()
    else:
        assert len(pool.tasks) == 4
        pool.finish()
    assert sorted(provider.calls) == ["write", "writes"]
    assert widget.output.toPlainText() == "译文：write"
    assert widget.dictionary_result.word == "write"
    assert not widget._busy and not widget._workers


def test_failed_inflight_resubmit_can_be_retried(card, monkeypatch):
    widget, pool, provider, _ = card
    original = provider.translate

    def fail(*args, **kwargs):
        raise TranslationProviderError("network", "网络连接失败。")

    monkeypatch.setattr(provider, "translate", fail)
    widget.input.setPlainText("Try again.")
    widget.lookup()
    widget.close()
    widget.show()
    widget.focus_lookup()
    assert len(pool.tasks) == 1
    widget.lookup()
    assert len(pool.tasks) == 1
    pool.finish()
    assert "重试" in widget.status.text() and not widget._busy
    monkeypatch.setattr(provider, "translate", original)
    widget.lookup()
    pool.finish()
    assert widget.output.toPlainText() == "译文：Try again."


def test_retyping_same_word_without_enter_does_not_subscribe(card):
    widget, pool, provider, _ = card
    widget.input.setPlainText("write")
    widget.lookup()
    widget.input.setPlainText("writes")
    widget.input.setPlainText("write")
    pool.finish()
    assert widget.dictionary_result is None and not widget.output.toPlainText()
    widget.lookup()
    assert not pool.tasks and provider.calls == ["write"]
    assert widget.dictionary_result.word == "write"
    assert widget.output.toPlainText() == "译文：write"


@pytest.mark.parametrize("fails", [False, True])
def test_dictionary_notifies_after_early_save_and_switch_even_on_failure(card, monkeypatch, fails):
    widget, pool, _, _ = card
    events = []
    result = DictionaryResult("writes", "write", "/raɪts/")

    def lookup(*_):
        if fails:
            raise TimeoutError()
        return result

    monkeypatch.setattr(FreeDictionaryProvider, "lookup", lookup)
    widget.save_word_requested.connect(lambda word, *_: events.append((word, widget.dictionary_pending(word))))
    widget.dictionary_ready.connect(lambda word, item: events.append((word, widget.dictionary_pending(word), item)))
    widget.input.setPlainText("writes")
    widget.lookup()
    pool.tasks.pop(1).run()
    widget.save_word_button.click()
    assert events == [("writes", True)]
    widget.input.setPlainText("Another sentence.")
    widget.lookup()
    pool.finish()
    assert events == [("writes", True), ("writes", False, None if fails else result)]
    assert widget.dictionary_result is None and not widget.phonetic.text()
    assert widget.output.toPlainText() == "译文：Another sentence."
    widget.input.setPlainText("writes")
    widget.lookup()
    assert len(pool.tasks) == int(fails)


def test_reusing_one_inflight_segment_does_not_resume_a_previous_article(card):
    widget, pool, provider, _ = card
    widget.mode.setCurrentIndex(1)
    widget.input.setPlainText("First sentence.\nNever submitted on its own.")
    widget.lookup()
    widget.mode.setCurrentIndex(0)
    widget.input.setPlainText("First sentence.")
    widget.lookup()
    pool.finish()
    assert provider.calls == ["First sentence."]
    assert widget.output.toPlainText() == "译文：First sentence."
    assert widget.save_sentence_button.isVisible()


def test_quick_word_only_submits_on_enter_and_caches_details(card, monkeypatch):
    widget, pool, provider, ctx = card
    lookups, words, sentences = [], [], []

    def dictionary(_, word):
        lookups.append(word)
        return DictionaryResult(word, word, "/tʃek/")

    def translate(self, source, **_kwargs):
        self.calls.append(source)
        return TranslationResult("检查", [
            {"expression": "Check the log.", "meaning": "检查日志。"},
            {"expression": "pay the check", "meaning": "付账"},
        ])

    monkeypatch.setattr(FreeDictionaryProvider, "lookup", dictionary)
    monkeypatch.setattr(provider, "translate", translate)
    widget.save_word_requested.connect(lambda *args: words.append(args))
    widget.save_sentence_requested.connect(lambda *args: sentences.append(args))
    widget.focus_lookup()
    assert widget.input.hasFocus()
    QTest.keyClicks(widget.input, "check")
    assert not pool.tasks and not provider.calls and not lookups
    QTest.keyClick(widget.input, Qt.Key.Key_Return)
    pool.tasks.pop(0).run()
    assert not widget.save_word_button.isVisible()
    pool.finish()
    assert widget.phonetic.text() == "/tʃek/"
    assert provider.prompts == [WORD_LOOKUP_PROMPT]
    text = widget.output.toPlainText()
    assert text.startswith("检查") and "Check the log." in text and "检查日志。" in text
    assert "付账" not in text and widget.more_button.isVisible()
    widget.more_button.click()
    assert "付账" in widget.output.toPlainText()
    widget.copy_button.click()
    assert QApplication.clipboard().text() == "检查"
    widget.more_button.click()
    assert "付账" not in widget.output.toPlainText()
    assert widget.save_word_button.isVisible() and widget.save_sentence_button.isVisible()
    assert not words and not sentences
    widget.save_word_button.click()
    widget.save_sentence_button.click()
    assert words == [("check", "检查", "Check the log.", "检查日志。")]
    assert sentences == [("Check the log.", "检查日志。")]
    widget.show_save_result("已加入生词")
    assert widget.status.text() == "已加入生词" and widget.input.hasFocus()
    assert ctx.translation_service.get(widget._parts[0].sentence_hash).prompt_version == WORD_LOOKUP_VERSION
    ctx.credential_store.delete()
    widget.lookup()
    assert not pool.tasks and lookups == ["check"] and provider.calls == ["check"]
    assert "Check the log." in widget.output.toPlainText()
    widget.input.setPlainText("replace")
    assert not widget.save_word_button.isVisible() and not widget.save_sentence_button.isVisible()
    assert widget.dictionary_result is None


def test_sentence_save_and_long_draft_are_independent(card):
    widget, pool, provider, _ = card
    saved = []
    widget.save_sentence_requested.connect(lambda *args: saved.append(args))
    widget.input.setPlainText("Please check the log.")
    widget.lookup()
    pool.finish()
    assert widget.save_sentence_button.isVisible() and not widget.save_word_button.isVisible()
    widget.save_sentence_button.click()
    assert saved == [("Please check the log.", "译文：Please check the log.")]
    widget.mode.setCurrentIndex(1)
    widget.input.setPlainText("First paragraph.\nSecond paragraph.")
    QTest.keyClick(widget.input, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    pool.finish()
    assert not widget.save_sentence_button.isVisible() and not widget.save_word_button.isVisible()
    assert provider.prompts == [None, None, None]
    QTest.keyClick(widget.input, Qt.Key.Key_Escape)
    assert not widget.isVisible()
    widget.show()
    widget.focus_lookup()
    assert widget.mode.currentIndex() == 0
    assert widget.input.textCursor().selectedText() == "Please check the log."
    widget.mode.setCurrentIndex(1)
    assert widget.input.toPlainText() == "First paragraph.\nSecond paragraph."
    assert not pool.tasks


def test_word_legacy_cache_and_free_dictionary_fallback_without_key(card, monkeypatch):
    widget, pool, provider, ctx = card
    ctx.credential_store.delete()
    entry = DictionaryResult("check", "check", definitions=[
        {"definition": "to inspect", "example": "Check your <file>."},
        {"definition": "to stop"},
    ])
    monkeypatch.setattr(FreeDictionaryProvider, "lookup", lambda *_: entry)
    part = lookup_segments("check")[0]
    ctx.translation_service.prepare(part, provider="old", model="fixture")
    ctx.translation_service.complete(part.sentence_hash, TranslationResult("核对", []), provider="old", model="fixture")
    widget.input.setPlainText("check")
    widget.lookup()
    pool.finish()
    assert not provider.calls and "尚未配置" in widget.status.text()
    assert "核对" in widget.output.toPlainText()
    assert "Check your <file>." in widget.output.toPlainText()
    widget.more_button.click()
    assert "to inspect" in widget.output.toPlainText()


def test_stale_word_response_does_not_change_another_query_or_start_more_requests(card):
    widget, pool, provider, ctx = card
    widget.input.setPlainText("test")
    widget.lookup()
    widget.input.setPlainText("Read the report.")
    widget.lookup()
    pool.finish()
    assert widget.dictionary_result is None
    assert widget.output.toPlainText() == "译文：Read the report."
    assert not widget.save_word_button.isVisible()
    widget.mode.setCurrentIndex(1)
    widget.input.setPlainText("First.\nStop here.")
    widget.lookup()
    widget.close()
    pool.finish()
    assert provider.calls == ["test", "Read the report.", "First."]
    assert ctx.database.connect().execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 0
    assert not widget._workers


def test_enter_and_article_shortcut(card):
    widget, pool, provider, _ = card
    widget.input.setPlainText("A sentence.")
    QTest.keyClick(widget.input, Qt.Key.Key_Return)
    pool.finish()
    assert len(provider.calls) == 1
    widget.mode.setCurrentIndex(1)
    widget.input.setPlainText("Another sentence.")
    QTest.keyClick(widget.input, Qt.Key.Key_Return)
    assert len(provider.calls) == 1
    QTest.keyClick(widget.input, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    pool.finish()
    assert len(provider.calls) == 2


def test_pin_copy_speech_and_return(card):
    widget, _, _, _ = card
    assert widget.pin_button.text() == ""
    assert not widget.pin_button.icon().isNull()
    assert widget.pin_button.toolTip() == "置顶窗口"
    inactive_icon = widget.pin_button.icon().cacheKey()
    widget.pin_button.click()
    assert widget.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert widget.pin_button.isChecked()
    assert widget.pin_button.toolTip() == "取消置顶"
    assert widget.pin_button.accessibleName() == "取消置顶"
    assert widget.pin_button.icon().cacheKey() != inactive_icon
    widget.pin_button.click()
    assert not widget.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert not widget.pin_button.isChecked()
    assert widget.pin_button.toolTip() == "置顶窗口"
    widget.output.setPlainText("中文意思")
    widget.copy_button.click()
    assert QApplication.clipboard().text() == "中文意思"
    spoken, returned = [], []
    widget.speech_requested.connect(lambda *args: spoken.append(args))
    widget.return_requested.connect(lambda: returned.append(True))
    widget.input.setPlainText("Hello.")
    widget.speech_controls.play_button.click()
    assert spoken[0][0] == "Hello."
    widget.back_button.click()
    assert returned == [True]


def test_main_window_entry_and_return(card):
    from english_typing_trainer.ui.main_window import MainWindow
    _, _, _, context = card
    window = MainWindow(context)
    window.show()
    window.dictionary_mode_button.click()
    assert window.dictionary_card.isVisible() and window.isVisible()
    window.dictionary_card.back_button.click()
    assert window.isVisible() and not window.dictionary_card.isVisible()
    window.close()


def test_failed_query_can_retry_and_preserves_partial_result(card, monkeypatch):
    widget, pool, provider, _ = card
    widget.mode.setCurrentIndex(1)
    widget.input.setPlainText("First paragraph.\nSecond paragraph.")
    original = provider.translate
    def fail_second(self, text, **kwargs):
        if text == "Second paragraph.":
            raise TranslationProviderError("network", "网络连接失败。")
        return original(self, text, **kwargs)
    monkeypatch.setattr(provider, "translate", fail_second)
    widget.lookup()
    pool.finish()
    assert "First paragraph." in widget.output.toPlainText()
    assert "重试" in widget.status.text()
    widget.lookup()
    assert widget.output.toPlainText() == "译文：First paragraph."
    pool.finish()
    assert widget.output.toPlainText() == "译文：First paragraph."
    assert "重试" in widget.status.text()
    monkeypatch.setattr(provider, "translate", original)
    widget.lookup()
    pool.finish()
    assert "Second paragraph." in widget.output.toPlainText()
    assert provider.calls.count("First paragraph.") == 1


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_card_compact_theme_layout(card, theme, tmp_path):
    from english_typing_trainer.ui.theme import apply_theme
    widget, pool, _, _ = card
    apply_theme(widget, theme)
    widget.resize(440, 570)
    widget.input.setPlainText("This is an example sentence.")
    widget.lookup()
    pool.finish()
    QApplication.processEvents()
    assert widget.input.width() > 300
    assert widget.output.height() > 120
    assert widget.back_button.geometry().right() <= widget.width()
    assert widget.grab().save(str(tmp_path / f"dictionary-{theme}.png"))
