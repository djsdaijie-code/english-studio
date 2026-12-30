"""Shared form controls. Qt still handles input, validation, selection and accessibility."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDateEdit, QDoubleSpinBox, QListView, QSizePolicy,
    QSpinBox, QStyle, QStyledItemDelegate, QToolButton,
)


def _dark(widget):
    return widget.palette().window().color().lightness() < 128


def _ink(widget):
    return QColor("#99edc3" if _dark(widget) else "#096431")


def _stroke(p, color, points):
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    path = QPainterPath()
    path.moveTo(*points[0])
    for xy in points[1:]:
        path.lineTo(*xy)
    p.drawPath(path)


def _arrow(widget, opened):
    with QPainter(widget) as p:
        p.translate(widget.width() - 19, widget.height() / 2)
        if not widget.isEnabled():
            p.setOpacity(0.45)
        if opened:
            p.scale(1, -1)
        color = widget.palette().text().color() if widget.property("quietArrow") else _ink(widget)
        _stroke(p, color, [(-5, -2.5), (0, 2.5), (5, -2.5)])


class CalendarField(QDateEdit):
    def paintEvent(self, event):
        super().paintEvent(event)
        if self.calendarPopup():
            _arrow(self, self.calendarWidget().isVisible())


class _ChoiceRow(QStyledItemDelegate):
    def sizeHint(self, option, index):
        hint = super().sizeHint(option, index)
        return QSize(hint.width() + 48, max(36, hint.height() + 10))

    def paint(self, p, option, index):
        self.initStyleOption(option, index)
        combo = self.parent()
        current = combo.currentIndex() == index.row()
        dark = _dark(combo)
        rect = option.rect
        p.save()
        if current:
            p.fillRect(rect, QColor("#214e39" if dark else "#dff8e6"))
        elif option.state & (QStyle.State_Selected | QStyle.State_MouseOver):
            p.fillRect(rect, QColor("#2a3d34" if dark else "#f0f4f2"))
        if not (option.state & QStyle.State_Enabled):
            p.setOpacity(0.45)
        font = option.font
        if current:
            font.setWeight(font.Weight.DemiBold)
        p.setFont(font)
        p.setPen(_ink(combo) if current else combo.palette().text().color())
        label = rect.adjusted(12, 0, -34, 0)
        if not option.icon.isNull():
            option.icon.paint(p, label.x(), rect.center().y() - 8, 16, 16)
            label.adjust(23, 0, 0, 0)
        text = p.fontMetrics().elidedText(option.text, Qt.ElideRight, label.width())
        p.drawText(label, Qt.AlignLeft | Qt.AlignVCenter, text)
        if current:
            p.translate(rect.right() - 17, rect.center().y())
            _stroke(p, _ink(combo), [(-6, 0), (-2, 4), (6, -5)])
        p.restore()


class ChoiceBox(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        view = QListView()
        view.setObjectName("ChoiceList")
        view.setMouseTracking(True)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setView(view)
        popup = view.window()
        popup.setObjectName("ChoicePopup")
        popup.setFrameShape(popup.Shape.NoFrame)
        self.setItemDelegate(_ChoiceRow(self))
        self.setMaxVisibleItems(10)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, event):
        super().paintEvent(event)
        _arrow(self, self.view().isVisible())

    def showPopup(self):
        view = self.view()
        popup = view.window()
        # Keep native list navigation and screen placement. Give the popup a
        # small gap only if it fits on the same side of the field.
        # A compact filter still needs room for its longest option and the check.
        available = self.screen().availableGeometry().width()
        view.setMinimumWidth(min(view.sizeHintForColumn(0) + 18, 480, available))
        super().showPopup()
        if not view.isVisible():
            return
        path = QPainterPath()
        path.addRoundedRect(QRectF(popup.rect()), 9, 9)
        popup.setMask(QRegion(path.toFillPolygon().toPolygon()))
        bounds = self.screen().availableGeometry()
        top = self.mapToGlobal(QPoint()).y()
        dy = 5 if popup.y() >= top else -5
        if bounds.contains(popup.geometry().translated(0, dy)):
            popup.move(popup.x(), popup.y() + dy)
        self.update()


class SettingSwitch(QCheckBox):
    def __init__(self, label):
        super().__init__(label)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 72, 38)

    def hitButton(self, point):
        return self.rect().contains(point)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            if not self.isEnabled():
                p.setOpacity(0.5)
            dark = _dark(self)
            edge = QColor("#385946" if dark else "#d7e5de")
            if self.hasFocus() or self.underMouse():
                edge = _ink(self)
            p.setPen(QPen(edge, 1))
            if not self.text():
                if self.hasFocus():
                    p.setBrush(Qt.NoBrush)
                    p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, 2, -.5, -2), 15, 15)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(("#3aa86d" if dark else "#287332") if self.isChecked()
                                  else ("#59625d" if dark else "#c5c9c7")))
                p.drawRoundedRect(QRectF(4, 7, 44, 22), 11, 11)
                p.setBrush(Qt.white)
                p.drawEllipse(QRectF(28 if self.isChecked() else 6, 9, 18, 18))
                return
            p.setBrush(self.palette().window())
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 9, 9)
            p.setPen(self.palette().windowText().color())
            p.drawText(self.rect().adjusted(11, 0, -55, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#108044" if self.isChecked() else "#84988c"))
            p.translate(self.width() - 46, self.height() / 2 - 10)
            p.drawRoundedRect(QRectF(0, 0, 36, 20), 10, 10)
            p.setBrush(Qt.white)
            p.drawEllipse(QRectF(18 if self.isChecked() else 2, 2, 16, 16))


class _StepButtons:
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setButtonSymbols(self.ButtonSymbols.NoButtons)
        self.minus = self._button("−", "减少", self.stepDown)
        self.plus = self._button("+", "增加", self.stepUp)
        self.valueChanged.connect(self._sync_buttons)

    def _button(self, sign, name, step):
        button = QToolButton(self)
        button.setObjectName("StepButton")
        button.setText(sign)
        button.setAccessibleName(name)
        button.setFocusPolicy(Qt.NoFocus)
        button.setCursor(Qt.PointingHandCursor)
        button.setAutoRepeat(True)
        button.clicked.connect(step)
        return button

    def _sync_buttons(self):
        flags = self.stepEnabled()
        self.minus.setEnabled(bool(flags & self.StepEnabledFlag.StepDownEnabled))
        self.plus.setEnabled(bool(flags & self.StepEnabledFlag.StepUpEnabled))

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_buttons()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.minus.setGeometry(5 if self.property("centerSteps") else self.width() - 70, (self.height() - 26) // 2, 29, 26)
        self.plus.setGeometry(self.width() - 35, (self.height() - 26) // 2, 29, 26)


class IntegerField(_StepButtons, QSpinBox):
    pass


class DecimalField(_StepButtons, QDoubleSpinBox):
    pass
