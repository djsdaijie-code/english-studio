from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QToolButton, QWidget

from english_typing_trainer.ui.controls import ChoiceBox
from english_typing_trainer.ui.theme import resolve_theme, resource_root


class SpeedButtons(QFrame):
    """Only an explicit click requests playback, including a click on the current rate."""
    activated = Signal(float)
    rates = (0.8, 1.0, 1.2)
    bar_width = 190

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SpeedButtons")
        self.setFixedSize(self.bar_width, 38)
        self.group = QButtonGroup(self)
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(0)
        for i, rate in enumerate(self.rates):
            if i:
                divider = QFrame()
                divider.setObjectName("SpeedDivider")
                divider.setFixedSize(1, 16)
                row.addWidget(divider, 0, Qt.AlignVCenter)
            button = QPushButton(f"{rate:.1f}×")
            button.setObjectName(f"Speed{i}")
            button.setCheckable(True)
            button.setFocusPolicy(Qt.NoFocus)
            button.setCursor(Qt.PointingHandCursor)
            button.setAccessibleName(f"以 {rate:.1f} 倍速重播原句")
            button.setToolTip(button.accessibleName())
            self.group.addButton(button, i)
            row.addWidget(button)
        self.group.idClicked.connect(lambda i: self.activated.emit(self.rates[i]))
        self.set_speed(1.0)
        self.theme("light")

    @property
    def speed(self):
        return self.rates[self.group.checkedId()]

    def set_speed(self, speed):
        index = self.rates.index(speed) if speed in self.rates else 1
        self.group.button(index).setChecked(True)

    def theme(self, name):
        dark = resolve_theme(name) == "dark"
        bg, edge, text, hover, active, ink = (
            ("#21372d", "#456555", "#e8f5ee", "#30533f", "#99edc3", "#123425") if dark else
            ("#f3f8f5", "#c9ded1", "#192e23", "#def3e5", "#0b6623", "#ffffff"))
        self.setStyleSheet(f"""
            QFrame#SpeedButtons {{ background:{bg}; border:1px solid {edge}; border-radius:19px; }}
            QFrame#SpeedDivider {{ background:{edge}; border:0; }}
            QToolTip {{ background:{bg}; color:{text}; border:1px solid {edge}; padding:4px 8px; font-size:15px; }}
            #SpeedButtons QPushButton {{ background:transparent; color:{text}; border:0;
                min-width:60px; max-width:60px; min-height:30px; max-height:30px;
                padding:0; margin:0; border-radius:5px; font-size:16px; }}
            #SpeedButtons QPushButton#Speed0 {{border-top-left-radius:15px; border-bottom-left-radius:15px;}}
            #SpeedButtons QPushButton#Speed2 {{border-top-right-radius:15px; border-bottom-right-radius:15px;}}
            #SpeedButtons QPushButton:hover {{ background:{hover}; }}
            #SpeedButtons QPushButton:checked {{ background:{active}; color:{ink}; font-weight:600; }}
            #SpeedButtons QPushButton:disabled {{ color:#81988a; background:transparent; }}
        """)


class SpeechControls(QWidget):
    play_requested = Signal(float)

    def __init__(self, parent=None, *, quick_speed=False) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.status_label = QLabel("")
        self.status_label.setProperty("role", "muted")
        self.speed_buttons = SpeedButtons() if quick_speed else None
        if quick_speed:
            self.status_label.setWordWrap(True)
        else:
            self.speed_combo = ChoiceBox()
            self.speed_combo.setMinimumWidth(72)
            for rate in SpeedButtons.rates:
                self.speed_combo.addItem(f"{rate:.1f}×", rate)

        self.play_button = QToolButton()
        self.play_button.setObjectName("SpeechButton")
        self.play_button.setIcon(QIcon(str(resource_root() / "icons" / "speaker.svg")))
        self.play_button.setToolTip("朗读当前句；完成后可按 Space 重听")
        self.play_button.clicked.connect(lambda: self.play_requested.emit(self.speed))

        layout.addWidget(self.status_label)
        layout.addWidget(self.speed_buttons if quick_speed else self.speed_combo)
        layout.addWidget(self.play_button)

    @property
    def speed(self) -> float:
        return self.speed_buttons.speed if self.speed_buttons else float(self.speed_combo.currentData())

    def set_speed(self, speed: float) -> None:
        if self.speed_buttons:
            self.speed_buttons.set_speed(speed)
            return
        index = self.speed_combo.findData(speed)
        self.speed_combo.setCurrentIndex(index if index >= 0 else 1)

    def set_state(self, state: str, message: str = "") -> None:
        self.status_label.setText(message)
        self.play_button.setEnabled(state != "loading")
        icon = "pause.svg" if state == "playing" else "speaker.svg"
        self.play_button.setIcon(QIcon(str(resource_root() / "icons" / icon)))
        self.play_button.setToolTip(
            {
                "loading": "正在生成语音",
                "playing": "暂停",
                "paused": "继续",
            }.get(state, "朗读当前句；完成后可按 Space 重听")
        )
