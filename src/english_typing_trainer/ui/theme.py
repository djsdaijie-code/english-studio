from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication, QWidget


def resource_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "resources"
    return Path(__file__).resolve().parents[3] / "resources"


def style_root() -> Path:
    return resource_root() / "styles"


def resolve_theme(theme_name: str) -> str:
    if theme_name == "system":
        app = QApplication.instance()
        if app and app.styleHints().colorScheme() == Qt.ColorScheme.Dark:
            return "dark"
        return "light"
    return theme_name if theme_name in {"light", "dark"} else "light"


def load_stylesheet(theme_name: str) -> str:
    theme_key = resolve_theme(theme_name)
    path = style_root() / f"{theme_key}.qss"
    controls = (style_root() / "controls.qss").read_text(encoding="utf-8")
    return path.read_text(encoding="utf-8") + "\n" + controls


def build_app_font(font_size: int = 14) -> QFont:
    if sys.platform == "darwin":
        return QFont("PingFang SC", font_size)
    for font_path in (
        Path(r"C:\Windows\Fonts\msyh.ttc"),
        Path(r"C:\Windows\Fonts\msyhbd.ttc"),
        Path(r"C:\Windows\Fonts\segoeui.ttf"),
        Path(r"C:\Windows\Fonts\seguibl.ttf"),
    ):
        if font_path.exists():
            QFontDatabase.addApplicationFont(str(font_path))
    font = QFont("Microsoft YaHei UI", font_size)
    font.setStyleStrategy(QFont.PreferAntialias)
    return font


def apply_theme(widget: QWidget, theme_name: str, *, font_size: int = 14) -> None:
    app = QApplication.instance()
    if app is not None:
        app.setFont(build_app_font(font_size))
    widget.setStyleSheet(load_stylesheet(theme_name))
