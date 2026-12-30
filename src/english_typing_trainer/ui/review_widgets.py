"""Presentation of the completed sentence, including legacy plain-text notes."""
from __future__ import annotations

import math
import re
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor, QFont, QFontDatabase, QPainter, QPen, QTextCharFormat, QTextLayout, QTextOption,
)
from PySide6.QtWidgets import QCheckBox, QLabel, QSizePolicy, QWidget


def smooth_font(font):
    # Use grayscale coverage on the review cards, including fractional Windows
    # scaling where RGB subpixel edges can leave a visible fringe.
    font.setStyleStrategy(QFont.PreferAntialias | QFont.PreferOutline | QFont.NoSubpixelAntialias)
    font.setHintingPreference(QFont.PreferNoHinting)
    return font


class ReviewIcon(QWidget):
    def __init__(self, kind):
        super().__init__()
        self.kind = kind
        self.setFixedSize(19, 19)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            dark = self.palette().window().color().lightness() < 128
            p.setPen(QPen(QColor("#99edc3" if dark else "#19743b"), 1.5))
            if self.kind == "chat":
                p.drawRoundedRect(QRectF(1.5, 2, 16, 12.5), 6, 6)
                p.drawLine(7, 14, 4, 17)
            else:
                p.drawRoundedRect(QRectF(3, 2, 13, 15), 2, 2)
                p.drawLine(6, 1, 6, 5)
                p.drawLine(6, 8, 13, 8)
                p.drawLine(6, 11, 10, 11)


class ExplainSwitch(QCheckBox):
    def __init__(self):
        super().__init__("自动讲解")
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("课程单句打完后自动显示讲解。优先读本机缓存，未缓存时仅发送本句英文给 DeepSeek，可能产生费用。")

    def sizeHint(self):
        return QSize(41 + self.fontMetrics().horizontalAdvance(self.text()), max(24, self.fontMetrics().height()))

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            y = (self.height() - 18) / 2
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#207b39" if self.isChecked() else "#85918c"))
            p.drawRoundedRect(QRectF(0, y, 32, 18), 9, 9)
            p.setBrush(Qt.white)
            p.drawEllipse(QRectF(16 if self.isChecked() else 2, y + 2, 14, 14))
            p.setPen(self.palette().windowText().color())
            p.drawText(self.rect().adjusted(40, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())


def explanation_points(text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) == 1:
        # Older cached answers were paragraphs. Keep punctuation inside quotes intact.
        lines = re.split(r"(?<=[。！？；])(?![”’」』）])", lines[0])
    points = [re.sub(r"^(?:[-*•·]\s*|\d+[、.)]\s*)", "", line.strip()) for line in lines]
    return [p for p in points if p]


class ExplanationText(QLabel):
    """Keep the original plain text accessible. Measure and paint with the same font."""
    def __init__(self):
        super().__init__()
        self.setObjectName("ExplanationText")
        self.setTextFormat(Qt.PlainText)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self._points = []
        self._font = smooth_font(QFont())
        # Register installed fonts for the offscreen Qt platform as well.
        for family, files in (("Georgia", ("georgia.ttf", "georgiab.ttf")), ("DengXian", ("Deng.ttf",))):
            if not QFontDatabase.hasFamily(family):
                for name in files:
                    path = Path("C:/Windows/Fonts") / name
                    if path.is_file():
                        QFontDatabase.addApplicationFont(str(path))
        self._font.setFamilies(["Georgia", "DengXian", "Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC"])
        self._font.setWeight(QFont.Normal)
        self._font.setPixelSize(17)

    def setText(self, text):
        super().setText(text)
        self._points = explanation_points(text)
        self.setFixedHeight(self.heightForWidth(self.width()))
        self.update()

    def clear(self):
        self.setText("")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.setFixedHeight(self.heightForWidth(event.size().width()))

    def heightForWidth(self, width):
        return self._layout(width)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            p.setPen(self.palette().windowText().color())
            self._layout(self.width(), p)

    def _layout(self, width, painter=None):
        y = 0
        opts = QTextOption()
        opts.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        bold = QTextCharFormat()
        bold.setFontWeight(QFont.Bold)
        for point in self._points:
            layout = QTextLayout(point, self._font)
            layout.setTextOption(opts)
            ranges = []
            for match in re.finditer(r"[A-Za-z]+(?:[ ’'-][A-Za-z]+)*", point):
                part = QTextLayout.FormatRange()
                part.start = len(point[:match.start()].encode("utf-16-le")) // 2
                part.length = len(match[0])
                part.format = bold
                ranges.append(part)
            layout.setFormats(ranges)
            layout.beginLayout()
            first = True
            while (line := layout.createLine()).isValid():
                line.setLineWidth(max(1, width - 24))
                line.setPosition(QPointF(23, y))
                if first and painter:
                    painter.save()
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QColor("#8b9da5"))
                    painter.drawEllipse(QPointF(8, y + line.height() / 2), 2.6, 2.6)
                    painter.restore()
                first = False
                y += line.height() + 4
            layout.endLayout()
            if painter:
                layout.draw(painter, QPointF())
            y += 3
        return max(0, math.ceil(y - 5))
