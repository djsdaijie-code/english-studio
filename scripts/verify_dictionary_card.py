"""Visible offline dictionary-card smoke with isolated data and no API calls."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication
from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.translation_provider import TranslationResult
from english_typing_trainer.ui.dictionary_card import lookup_segments
from english_typing_trainer.ui.main_window import MainWindow
from english_typing_trainer.ui.theme import apply_theme


def main():
    app = QApplication.instance() or QApplication([])
    output = ROOT / "artifacts" / "dictionary-card-smoke"
    output.mkdir(parents=True, exist_ok=True)
    context = build_app_context(output / "data", credential_store=MemoryCredentialStore(), tts_credential_store=MemoryCredentialStore())
    source = "Reading opens a window to the world."
    part = lookup_segments(source)[0]
    service = context.translation_service
    service.prepare(part, provider="offline-smoke", model="fixture")
    service.complete(part.sentence_hash, TranslationResult("阅读为我们打开一扇通往世界的窗。", []), provider="offline-smoke", model="fixture")
    window = MainWindow(context)
    window.resize(1280, 720)
    window.show()
    def settle():
        loop = QEventLoop()
        QTimer.singleShot(350, loop.quit)
        loop.exec()
    try:
        for theme in ("light", "dark"):
            apply_theme(window, theme)
            settle()
            assert window.grab().save(str(output / f"entry-{theme}.png"))
            window.dictionary_mode_button.click()
            card = window.dictionary_card
            card.resize(440, 570)
            card.input.setPlainText(source)
            card.lookup()
            settle()
            assert "阅读" in card.output.toPlainText()
            assert card.isVisible() and not window.isVisible()
            assert card.grab().save(str(output / f"card-{theme}.png"))
            card.pin_button.setChecked(True)
            settle()
            assert card.grab().save(str(output / f"card-pinned-{theme}.png"))
            card.back_button.click()
            assert window.isVisible()
        print("Visible offline smoke passed; screenshots:", output)
    finally:
        window.close()
        context.database.close()


if __name__ == "__main__":
    main()
