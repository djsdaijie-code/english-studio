import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.translation_provider import TranslationResult, TranslationProviderError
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
        def __init__(self, key, model, **_kwargs):
            if not key:
                raise TranslationProviderError("missing_key", "尚未配置 DeepSeek API Key。")
            self.model = model
        def translate(self, text, **_kwargs):
            self.calls.append(text)
            return TranslationResult("译文：" + text, [])
    monkeypatch.setattr("english_typing_trainer.ui.dictionary_card.DeepSeekTranslationProvider", Provider)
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
    from english_typing_trainer.services.dictionary_provider import DictionaryResult
    widget, pool, _provider, context = card
    monkeypatch.setattr("english_typing_trainer.ui.dictionary_card.FreeDictionaryProvider.lookup", lambda *_: DictionaryResult("you", "you", "/juː/"))
    context.credential_store.delete()
    widget.input.setPlainText("you")
    widget.lookup()
    pool.finish()
    assert widget.phonetic.text() == "/juː/"
    assert "尚未配置" in widget.status.text()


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
    assert window.dictionary_card.isVisible() and not window.isVisible()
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
