"""Course listening controls. All waveform samples come from decoded audio."""
from __future__ import annotations

from PySide6.QtCore import Qt, QPointF, QSize
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from english_typing_trainer.ui.speech_controls import SpeedButtons

COLORS = {"standard": "#078632", "first": "#ed8b0b", "latest": "#457fd1"}
NAMES = {"standard": "标准原音", "first": "首次录音", "latest": "最近录音"}
_PATHS = {
    "keyboard": "M2 5h20v14H2ZM5 9h.2M9 9h.2M13 9h.2M17 9h.2M5 12h.2M9 12h.2M13 12h.2M17 12h.2M8 15h8",
    "pencil": "M3 21l1-5L17 3q1-1 2 0l2 2q1 1 0 2L8 20ZM14 6l4 4",
    "bulb": "M9 18v-2a7 7 0 1 1 6 0v2ZM10 21h4",
    "bookmark": "M5 3h14v18l-7-5-7 5Z",
    "headset": "M3 17v-5a9 9 0 0 1 18 0v5M3 13h4v8H5q-2 0-2-2zM21 13h-4v8h2q2 0 2-2z",
    "play": "M5 4Q5 2 7 3L21 11Q22 12 21 13L7 21Q5 22 5 20Z",
    "stop": "M5 5H19V19H5Z",
    "compare": "M2 5L11 12L2 19ZM12 5L21 12L12 19Z",
    "lock": "M7 11V8a5 5 0 0 1 10 0v3M5 11h14v10H5ZM12 15v2",
    "eye": "M1 12Q12 -4 23 12Q12 28 1 12ZM9 12a3 3 0 1 0 6 0a3 3 0 1 0-6 0",
    "star": "M12 2l3 6.5 7 1-5 5 1.2 7-6.2-3.3-6.2 3.3 1.2-7-5-5 7-1Z",
    "again": "M3 10a9 9 0 1 1 1 7M3 4v6h6",
    "mic": "M9 5a3 3 0 1 1 6 0v7a3 3 0 0 1-6 0ZM5 11a7 7 0 0 0 14 0M12 18v4",
    "clock": "M21 12a9 9 0 1 1-18 0a9 9 0 1 1 18 0M12 6v6l4 2",
    "copy": "M4 8h12v13H4ZM8 4h12v12",
    "speaker": "M3 9h4l6-6v18l-6-6H3ZM16 8q4 4 0 8M19 5q6 7 0 14",
    "book": "M5 3h15v18H5ZM2 7h5M2 12h5M2 17h5M11 8h5",
}


def icon(name, color="#197541", filled=False):
    path = _PATHS[name]
    fill = color if filled else "none"
    svg = (f'<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">'
           f'<path d="{path}" stroke="{color}" stroke-width="1.8" fill="{fill}" '
           'stroke-linejoin="round" stroke-linecap="round"/></svg>')
    image = QPixmap(72, 72)
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        QSvgRenderer(svg.encode()).render(painter)
    return QIcon(image)


def button(label, callback, style="plain", symbol=None):
    b = QPushButton(label)
    b.setObjectName(style)
    b.setFocusPolicy(Qt.NoFocus)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(callback)
    if symbol:
        b.setIcon(icon(symbol, "white" if style == "primary" else "#388568", symbol == "compare"))
        b.setIconSize(QSize(20, 20))
    return b


def strip(*widgets, gap=8):
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(gap)
    for w in widgets:
        if w is None:
            layout.addStretch()
        else:
            layout.addWidget(w)
    return row


def group(*buttons):
    box = strip(*buttons, gap=0)
    box.setObjectName("pills")
    box.setFixedHeight(38)
    for b in buttons:
        b.setCheckable(True)
        b.setAutoExclusive(True)
    return box


def clock(seconds):
    ticks = max(1, round(seconds)) if seconds > 0 else 0
    return f"{ticks // 60:02d}:{ticks % 60:02d}"


class SentenceSteps(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(180, 18)
        self.hide()

    def show_step(self, index, total):
        self.index, self.total = index, total
        self.setVisible(total > 1)
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            count = min(20, self.total)
            step = self.width() / count
            for i in range(count):
                current = i <= self.index * count // self.total
                p.setPen(QPen(QColor("#08813c" if current else "#addfc7"),
                              min(7, step / 2), Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(i * step + 4, 9), QPointF((i + 1) * step - 5, 9))


class Waveform(QWidget):
    def __init__(self, kind):
        super().__init__()
        self.color = QColor(COLORS[kind])
        self.setMinimumSize(100, 44)
        self.setMaximumHeight(68)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.samples = ()
        self.progress = None

    def paintEvent(self, _):
        if not self.samples:
            return
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            count = max(1, min(len(self.samples), self.width() // 11))
            spacing = self.width() / count
            for i in range(count):
                start = i * len(self.samples) // count
                end = (i + 1) * len(self.samples) // count
                level = max(self.samples[start:end])
                color = QColor(self.color)
                if self.progress is not None and (i + .5) / count > self.progress:
                    color.setAlpha(68)
                p.setPen(QPen(color, min(6, spacing * .5), Qt.SolidLine, Qt.RoundCap))
                center = self.height() / 2
                height = max(.65, level * (center - 5))
                x = (i + .5) * spacing
                p.drawLine(QPointF(x, center - height), QPointF(x, center + height))


class Track(QFrame):
    def __init__(self, panel, kind):
        super().__init__()
        self.kind = kind
        self.setObjectName("track")
        self.play = button("", lambda: panel.play(kind))
        self.play.setAccessibleName("播放" + NAMES[kind])
        self.play.setIconSize(QSize(26, 26))
        self.play.setFixedWidth(42)
        title = QLabel(NAMES[kind])
        title.setObjectName("trackTitle")
        self.details = QLabel()
        self.details.setObjectName("sub")
        info = QVBoxLayout()
        info.setSpacing(2)
        info.addStretch()
        info.addWidget(title)
        info.addWidget(self.details)
        info.addStretch()
        self.wave = Waveform(kind)
        self.time = QLabel("--:--")
        self.time.setAlignment(Qt.AlignCenter)
        self.time.setMinimumWidth(76)
        self.seconds = 0
        if kind == "standard":
            self.action = SpeedButtons()
            self.action.activated.connect(panel.speed_changed)
        elif kind == "first":
            self.action = button("已锁定", panel.delete_first, "locked")
        else:
            self.action = button("我来读", panel.toggle_record, "outline", "mic")
        if kind != "standard":
            self.action.setFixedWidth(140)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 10, 4, 10)
        row.setSpacing(12)
        row.addWidget(self.play)
        row.addLayout(info)
        self.details.setMinimumWidth(165)
        row.addWidget(self.wave, 1)
        row.addWidget(self.time)
        actions = QHBoxLayout()
        actions.setContentsMargins(SpeedButtons.bar_width - self.action.width(), 0, 0, 0)
        actions.addWidget(self.action)
        row.addLayout(actions)
        self.set_playing(False)
        self.setMaximumHeight(108)

    def set_playing(self, playing):
        self.play.setIcon(icon("stop" if playing else "play", COLORS[self.kind], playing))
        self.play.setToolTip(("停止" if playing else "播放") + NAMES[self.kind])
        self.wave.progress = 0 if playing else None
        self.wave.update()

    def display(self, seconds=0, samples=()):
        self.seconds = seconds
        self.wave.samples = samples
        self.wave.update()
        self.time.setText(clock(seconds) if seconds else "--:--")

    def set_take(self, take, *, shared=False, pending=False):
        if take:
            self.display(take.seconds, take.samples)
        else:
            self.display()
        self.play.setEnabled(bool(take))
        self.details.setText(f"{take.date} · 第 {take.number} 次" if take else "尚未录音")
        if shared:
            self.details.setToolTip("首次与最近共用同一份录音。再录一次即可对比。")
        else:
            self.details.setToolTip("")
        if self.kind == "first":
            self.action.setEnabled(bool(take))
            self.action.setIcon(icon("lock", "#df8011") if take else QIcon())
            self.action.setToolTip("首次录音受保护。点击可确认删除。" if take else "")
            self.action.setText("已锁定" if take else "待录音" if pending else "首次保留")
            if pending:
                self.details.setText("下次录音将自动锁定")
        else:
            self.action.setText("重新录音" if take else "我来读")
            self.action.setToolTip("按 R 开始录音，再按 R 停止并保存")
            self.action.setIcon(icon("again" if take else "mic"))
