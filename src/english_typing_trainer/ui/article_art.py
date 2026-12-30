"""Local, deterministic landscape covers. Never send article titles to an image service."""
from __future__ import annotations

from functools import lru_cache
from random import Random

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPixmap, QPolygonF, QRadialGradient,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QFrame

from english_typing_trainer.ui.navigation_icons import navigation_icon
from english_typing_trainer.ui.theme import resource_root


def _gradient(length, *colors, horizontal=False):
    brush = QLinearGradient(0, 0, length if horizontal else 0, 0 if horizontal else length)
    for i, color in enumerate(colors):
        brush.setColorAt(i / (len(colors) - 1), QColor(color))
    return brush


def _round(p, rect, radius):
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.setClipPath(path)


_SKIES = (
    ("#c6e7e2", "#fffde1", "#517f65"),
    ("#ffdcc6", "#fff2d2", "#426787"),
    ("#cceff4", "#fffde5", "#207268"),
    ("#fbca98", "#fff2ee", "#805373"),
    ("#c4defd", "#fffbe6", "#2c5680"),
    ("#f2dcb5", "#fff9dd", "#6b7436"),
)


@lru_cache(maxsize=32)
def _scene(article_id, digest):
    rng = Random(digest)
    variant = (article_id - 1) % len(_SKIES)
    sky, mist, ink = _SKIES[variant]
    image = QPixmap(720, 480)
    with QPainter(image) as p:
        p.scale(2, 2)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.fillRect(0, 0, 360, 240, _gradient(178, sky, mist))

        def shape(points, brush):
            p.setBrush(brush)
            p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in points]))

        sun = QPointF(rng.randint(140, 266), rng.randint(47, 94))
        glow = QRadialGradient(sun, 94)
        glow.setColorAt(0, QColor("#fff7bb"))
        glow.setColorAt(1, QColor("#00ffffff"))
        p.setBrush(glow)
        p.drawEllipse(sun, 94, 94)
        p.setBrush(QColor("#fffef2"))
        p.drawEllipse(sun, 15, 15)
        for layer in range(4):
            p.setOpacity(.15 + layer * .14)
            points = [(0, 233)]
            h = 100 + layer * 19
            for x in range(0, 370, 9):
                h = h * .83 + (108 + layer * 20) * .17 + rng.uniform(-10, 10)
                points.append((x, h - abs(x - 180) * .21))
            shape(points + [(360, 240)], _gradient(215, ink, ink, mist))
        p.setOpacity(1)
        p.fillRect(0, 159, 360, 81, _gradient(240, sky, mist, sky, "#82b9b2", ink))
        for _ in range(215):
            x, y = rng.randint(0, 360), rng.randint(160, 240)
            p.fillRect(x, y, rng.randint(4, 35), 1, QColor("#94fff6d8" if abs(x-sun.x()) < 25 else "#50ecffff"))
        for side in (0, 360):
            direction = 1 if not side else -1
            for n in range(4):
                reach = (156 - n * 33) * rng.uniform(.75, 1.12)
                base = 159 + n * 14
                p.setOpacity(.45 + .17 * n)
                shape([(side, base-26), (side+direction*reach, base), (side, base+35)], QColor(ink))
                for i in range(14):
                    ratio = rng.random()
                    x = side + direction * reach * ratio
                    y = base - 12 * (1-ratio)
                    h = (1.25 - ratio) * (14 + n * 15) * rng.uniform(.5, 1.4)
                    shape([(x-h*.23,y), (x,y-h), (x+h*.23,y)], QColor(ink))
        p.setOpacity(1)
        if variant in (0, 5):
            shape([(175, 155), (210, 155), (355, 240), (32, 240)], _gradient(240, mist, mist, "#b6ccc2"))
            for side in (-1, 1):
                for distance in (25, 40, 62, 100, 153):
                    x = 189 + distance * side
                    y = 143 + distance * .43
                    h = distance * 1.7
                    p.setOpacity(min(1, .27 + distance / 140))
                    shape([(x-3-distance*.04, y), (x, y-h), (x+3+distance*.04, y)], QColor("#345645"))
                    for _ in range(90):
                        center = QPointF(x+rng.gauss(0,h*.25), y-h+rng.gauss(0,h*.20))
                        p.setBrush(QColor(rng.choice([ink, "#83b264", "#9acb74", "#548f61", "#b2d881", "#48784f"])))
                        p.drawEllipse(center, h*.085, h*.055)
            p.setOpacity(1)
            p.fillRect(259, 80, 3, 110, QColor("#264845"))
            shape([(248, 72), (260, 60), (273, 72), (267, 96), (254, 96)], QColor("#274348"))
            shape([(251, 73), (270, 73), (265, 93), (256, 93)], QColor("#fff7b4"))
            glow = QRadialGradient(QPointF(260, 82), 34)
            glow.setColorAt(0, QColor("#c5ffed98"))
            glow.setColorAt(1, QColor("#00ffea66"))
            p.setBrush(glow)
            p.drawEllipse(QPointF(260, 82), 34, 34)
        elif variant == 2:
            for x, y, radius in [(95,183,20), (249,199,26), (133,211,34), (196,188,25), (247,235,32)]:
                p.setBrush(_gradient(215, "#c6e681", "#97d880", "#388266"))
                p.drawEllipse(QPointF(x, y), radius, radius * .45)
                if x in (133, 249):
                    for angle in (-62, 62, -35, 35, 0):
                        p.save()
                        p.translate(x, y-4)
                        p.rotate(angle)
                        p.setBrush(_gradient(12, "#ffe2d5", "#ee829a"))
                        p.drawEllipse(QPointF(0,-radius*.36), radius*.23, radius*.48)
                        p.restore()
                    p.setBrush(QColor("#edaf48"))
                    p.drawEllipse(QPointF(x, y-6), 6, 3)
        elif variant == 3:
            x = 188
            p.fillRect(x, 102, 3, 80, QColor(ink))
            shape([(x+5,105),(x+5,172),(x+52,172)], QColor("#fffbde"))
            shape([(x-3,124),(x-3,172),(x-39,172)], QColor("#ffe1b9"))
            shape([(x-49,177),(x+52,177),(x+38,191),(x-35,191)], QColor(ink))
        elif variant == 4:
            p.fillRect(0, 166, 360, 8, QColor("#657382"))
            for x in range(0, 360, 50):
                p.fillRect(x, 174, 7, 34, QColor("#5d6879"))
            for x in (81, 132, 183, 234):
                p.setBrush(QColor("#ffefd1"))
                p.drawRoundedRect(QRectF(x, 143, 49, 22), 4, 4)
                p.fillRect(x, 159, 49, 5, QColor("#238da4"))
                for i in range(5):
                    p.fillRect(x+3+9*i, 147, 7, 9, QColor("#375675"))
        for _ in range(950):
            p.fillRect(rng.randrange(360), rng.randrange(240), 2, 2, QColor("#18ffffff"))
    return image


def thumbnail(article):
    return _thumbnail(article.id, article.content_hash)


@lru_cache(maxsize=256)
def _thumbnail(article_id, digest):
    result = QPixmap(144, 156)
    result.fill(Qt.transparent)
    with QPainter(result) as p:
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        _round(p, QRectF(0, 0, 144, 156), 16)
        p.drawPixmap(result.rect(), _scene(article_id, digest), QRect(140, 0, 443, 480))
    result.setDevicePixelRatio(3)
    return result


class Cover(QFrame):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(142)
        self.setMaximumHeight(220)
        self.article = None
        self.meta = ""

    def paintEvent(self, event):
        if not self.article:
            return
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
            w, h = self.width(), self.height()
            _round(p, QRectF(self.rect()), 13)
            dark = self.palette().window().color().lightness() < 128
            bg = "#1d372e" if dark else "#eef9f1"
            width = int(h * 1.5)
            p.fillRect(0, 0, w, h, QColor(bg))
            p.drawPixmap(w-width, 0, width, h, _scene(self.article.id, self.article.content_hash))
            fade = QLinearGradient(w-width, 0, w-width*.32, 0)
            for stop, alpha in ((0, 255), (.37, 218), (1, 55 if dark else 0)):
                color = QColor(bg)
                color.setAlpha(alpha)
                fade.setColorAt(stop, color)
            p.fillRect(w-width, 0, width, h, fade)
            p.setPen(QColor("#edfff5" if dark else "#142e22"))
            font = QFont("Georgia")
            font.setBold(True)
            font.setItalic(self.article.title.isascii())
            font.setPixelSize(min(38, w//17))
            p.setFont(font)
            box = QRectF(24, 8, w*.64, h-49)
            title = self.article.title[:160] + ("…" if len(self.article.title) > 160 else "")
            flags = Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap
            while not box.contains(p.boundingRect(box, flags, title).adjusted(2, 2, -2, -2)) and font.pixelSize() > 20:
                font.setPixelSize(font.pixelSize()-2)
                p.setFont(font)
            if p.boundingRect(box, flags, title).height() > box.height() or p.boundingRect(box, flags, title).width() > box.width():
                title = p.fontMetrics().elidedText(title, Qt.ElideRight, int(box.width()))
            p.drawText(box, flags, title)
            font = self.font()
            font.setPixelSize(16)
            p.setFont(font)
            p.drawText(25, h-26, self.meta)


def document_icon(mode):
    color = {"typing": "#249032", "reading": "#168dcf", "chinese": "#dc7805"}[mode]
    pix = QPixmap(114, 129)
    pix.fill(Qt.transparent)
    with QPainter(pix) as p:
        p.scale(3, 3)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        path = QPainterPath()
        path.addRoundedRect(1, 1, 36, 41, 5, 5)
        p.setClipPath(path)
        shape = QPolygonF([QPointF(x, y) for x,y in [(0, 0),(25, 0),(38, 13),(38, 43),(0, 43)]])
        p.setBrush(_gradient(42, "#12"+color[1:], "#47"+color[1:]))
        p.drawPolygon(shape)
        p.setBrush(QColor("#70"+color[1:]))
        p.drawPolygon(QPolygonF([QPointF(25,0), QPointF(25,13), QPointF(38,13)]))
        if mode == "chinese":
            font = QFont("Microsoft YaHei UI")
            font.setPixelSize(18)
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor(color))
            p.drawText(10, 33, "文")
        else:
            navigation_icon(mode, color, 22).paint(p, 8, 15, 22, 22)
    pix.setDevicePixelRatio(3)
    return pix


class EntryCard(QFrame):
    def __init__(self, mode):
        super().__init__()
        self.setObjectName("EntryCard")
        self.setProperty("mode", mode)
        self.art = QSvgRenderer(str(resource_root() / "icons" / f"shelf-{mode}.svg"))
        self.setMinimumHeight(145)
        self.setMaximumHeight(202)

    def paintEvent(self, event):
        super().paintEvent(event)
        size = min(self.height()-18, self.width()-172, int(self.width()*.41))
        if size > 48:
            with QPainter(self) as p:
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                self.art.render(p, QRectF(self.width()-size-9, (self.height()-size)//2 + 5, size, size))
