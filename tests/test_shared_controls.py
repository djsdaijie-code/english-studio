"""Real Qt input against the themed fields, including the small Windows layout."""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QScrollBar

from english_typing_trainer.models.settings import AppSettings
from english_typing_trainer.ui.history_page import HistoryPage
from english_typing_trainer.ui.settings_page import SettingsPage
from english_typing_trainer.ui.theme import apply_theme


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(params=["light", "dark"])
def settings(app, request):
    page = SettingsPage("test")
    page.load_settings(AppSettings())
    apply_theme(page, request.param)
    page.resize(980, 720)
    page.show()
    app.processEvents()
    yield page
    page.close()
    page.deleteLater()
    app.processEvents()


def test_steps_limits_direct_input_and_switch(settings):
    settings.tabs[1].click()
    accuracy = settings.target_accuracy_spin
    assert accuracy.decimals() == 1 and accuracy.singleStep() == 0.5
    accuracy.setValue(98)
    QTest.mouseClick(accuracy.plus, Qt.LeftButton)
    assert accuracy.value() == 98.5
    QTest.mouseClick(accuracy.minus, Qt.LeftButton)
    assert accuracy.value() == 98
    for field in [accuracy, settings.font_size_spin, settings.target_wpm_spin]:
        settings.tabs[0 if field is settings.font_size_spin else 1].click()
        field.setValue(field.maximum())
        assert not field.plus.isEnabled()
        QTest.keyClick(field, Qt.Key_Down)
        assert field.value() == field.maximum() - field.singleStep()
        field.setValue(field.minimum())
        assert not field.minus.isEnabled() and field.plus.isEnabled()
        assert field.minus.geometry().right() < field.lineEdit().x()
        assert field.lineEdit().geometry().right() < field.plus.x()
    field = settings.target_wpm_spin
    field.setFocus()
    field.selectAll()
    QTest.keyClicks(field, "123")
    QTest.keyClick(field, Qt.Key_Return)
    assert settings.build_settings().target_wpm == 123
    switch = settings.case_sensitive_checkbox
    before = switch.isChecked()
    QTest.mouseClick(switch, Qt.LeftButton, pos=QPoint(switch.width()-15, 16))
    assert settings.build_settings().case_sensitive != before
    QTest.keyClick(switch, Qt.Key_Space)
    assert switch.isChecked() == before


def test_menu_hover_cancel_and_selection(settings, app):
    settings.tabs[1].click()
    combo = settings.idle_pause_combo
    combo.setCurrentIndex(2)
    combo.showPopup()
    app.processEvents()
    view = combo.view()
    assert view.isVisible() and view.verticalScrollBar().maximum() == 0
    target = view.visualRect(combo.model().index(3, 0)).center()
    QTest.mouseMove(view.viewport(), target)
    assert combo.currentData() == 3
    QTest.keyClick(view, Qt.Key_Escape)
    assert not view.isVisible() and combo.currentData() == 3
    combo.showPopup()
    app.processEvents()
    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=target)
    assert settings.build_settings().idle_pause_seconds == 5
    combo.showPopup()
    QTest.keyClick(view, Qt.Key_Up)
    QTest.keyClick(view, Qt.Key_Return)
    assert combo.currentData() == 3


@pytest.mark.parametrize("horizontal", [False, True])
def test_scrollbar_edge_drag_and_fixed_extent(app, horizontal):
    bar = QScrollBar(Qt.Horizontal if horizontal else Qt.Vertical)
    apply_theme(bar, "light")
    bar.setRange(0, 500)
    bar.setPageStep(150)
    bar.resize(bar.sizeHint().expandedTo(bar.minimumSizeHint()))
    if horizontal:
        bar.resize(360, bar.sizeHint().height())
    else:
        bar.resize(bar.sizeHint().width(), 360)
    bar.show()
    app.processEvents()
    try:
        extent = bar.height() if horizontal else bar.width()
        assert extent == 14
        start = QPoint(25, 1) if horizontal else QPoint(1, 25)
        end = QPoint(160, 1) if horizontal else QPoint(1, 160)
        size = bar.size()
        QTest.mouseMove(bar, start)
        QTest.mousePress(bar, Qt.LeftButton, pos=start)
        assert bar.isSliderDown()
        QTest.mouseMove(bar, end)
        QTest.mouseRelease(bar, Qt.LeftButton, pos=end)
        assert bar.size() == size and bar.value() > 0
    finally:
        bar.close()


def test_compact_history_calendar_and_checkbox(app):
    page = HistoryPage()
    apply_theme(page, "light")
    page.resize(1052, 673)
    page.show()
    app.processEvents()
    try:
        assert page.minimumSizeHint().width() <= 1052
        assert type(page.desc_checkbox) is QCheckBox
        date = page.start_date
        QTest.mouseClick(date, Qt.LeftButton, pos=QPoint(date.width() - 18, date.height() // 2))
        app.processEvents()
        assert date.calendarWidget().isVisible()
        QTest.keyClick(date.calendarWidget(), Qt.Key_Escape)
    finally:
        page.close()
