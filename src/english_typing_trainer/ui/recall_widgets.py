"""Keyboard-friendly components for the daily vocabulary exercise."""
from PySide6.QtCore import Qt, QRectF, QSize, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QKeySequence
from PySide6.QtWidgets import QLineEdit, QPushButton, QLabel, QHBoxLayout, QWidget

from english_typing_trainer.ui.navigation_icons import navigation_icon


class Option(QPushButton):
    def __init__(self, letter):
        super().__init__()
        self.setObjectName("RecallOption")
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 6, 10, 6)
        row.setSpacing(15)
        self.badge = QLabel(letter)
        self.badge.setObjectName("RecallLetter")
        self.badge.setFixedSize(42, 38)
        self.badge.setAlignment(Qt.AlignCenter)
        self.label = QLabel()
        self.label.setTextFormat(Qt.PlainText)
        self.label.setWordWrap(True)
        for child in (self.badge, self.label):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
            row.addWidget(child)
        row.setStretch(1, 1)

    def set_option(self, value):
        self.label.setText(value)
        self.label.setStyleSheet(f"font-size:{max(16,min(26,260//len(value)))}px;font-weight:600;")
        self.setAccessibleName(self.badge.text() + " " + value)


class SoundWave(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(120)
        self.button = QPushButton(self)
        self.button.setObjectName("RecallListen")
        self.button.setAccessibleName("重听单词")
        self.button.setFixedSize(94, 94)
        self.button.setFocusPolicy(Qt.NoFocus)
        self.button.setCursor(Qt.PointingHandCursor)
        self.button.setIcon(navigation_icon("audio", "#ffffff", 54))
        self.button.setIconSize(QSize(54, 54))

    def resizeEvent(self, event):
        self.button.move((self.width()-94)//2, (self.height()-94)//2)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.translate(self.width()/2, self.height()/2)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(40, 178, 90, 30))
            for r in (60, 53):
                p.drawEllipse(QRectF(-r, -r, r*2, r*2))
            for i, h in enumerate((8, 16, 26, 18, 32, 44, 56, 36, 46, 28, 16, 24, 15, 10, 7)):
                p.setBrush(QColor(47, 188, 89, 210-abs(i-7)*24))
                for direction in (-1, 1):
                    x = direction * (80 + i * min(11, (self.width()/2-90)/15))
                    p.drawRoundedRect(QRectF(x-2.5, -h/2, 5, h), 2.5, 2.5)


class RecallInput(QLineEdit):
    replay = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("RecallInput")
        self.setContextMenuPolicy(Qt.NoContextMenu)
        self.setAcceptDrops(False)
        self.prefix = ""
        self.slots = 0
        self.phrase = False
        self.setMaxLength(500)
        self.setAttribute(Qt.WA_InputMethodEnabled, False)

    def prepare(self, word, prefix="", placeholder=""):
        self.prefix = prefix
        self.slots = len(word) if prefix else 0
        self.phrase = " " in word
        self.clear()
        self.setPlaceholderText(placeholder)
        self.setAccessibleName("输入剩余字母" if prefix else "输入英文单词")
        self.setFixedHeight(82 if prefix else 58)
        self.update()

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Paste) or event.matches(QKeySequence.Undo):
            return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.isAutoRepeat():
            return
        if event.key() == Qt.Key_Space and (not self.phrase or not self.text()):
            if not event.isAutoRepeat():
                self.replay.emit()
            return
        if self.prefix:
            if event.key() == Qt.Key_Backspace:
                self.setText(self.text()[:-1])
                self.textEdited.emit(self.text())
            elif event.text().isprintable() and len(event.text()) == 1 and len(self.text()) < self.slots-len(self.prefix):
                self.setText(self.text()+event.text())
                self.textEdited.emit(self.text())
            elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
                self.returnPressed.emit()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        if not self.prefix:
            super().paintEvent(event)
            return
        dark = self.palette().window().color().lightness() < 128
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            p.fillRect(self.rect(), QColor("#192e22" if dark else "#ffffff"))
            step = min(86, (self.width()-4)/self.slots)
            w = step-7
            h = min(w+4, 78)
            x = (self.width()-step*self.slots)/2 + 3.5
            value = self.prefix + self.text()
            font = self.font()
            font.setPixelSize(int(h*.6))
            font.setBold(True)
            p.setFont(font)
            green = QColor("#99edc3" if dark else "#10783d")
            for i in range(self.slots):
                rect = QRectF(x+i*step, (self.height()-h)/2, w, h)
                given = i < len(self.prefix)
                caret = self.hasFocus() and i == len(value)
                p.setPen(QPen(green if caret else QColor("#577662" if dark else "#c6ceca"), 2 if caret else 1.4))
                p.setBrush(QColor("#245336" if dark else "#dff8e6") if given else self.palette().window())
                p.drawRoundedRect(rect, 11, 11)
                p.setPen(green if given or caret else self.palette().windowText().color())
                if i < len(value):
                    p.drawText(rect, Qt.AlignCenter, value[i])
                elif caret:
                    p.fillRect(QRectF(rect.center().x()-1, rect.center().y()-h*.27, 2, h*.54), green)
