"""Hit-test the actual window so overlapping cards and overlays cannot pass."""

from __future__ import annotations

import os
from datetime import date, timedelta
from itertools import combinations

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.ui.main_window import MainWindow
from english_typing_trainer.ui.special_practice_page import PracticeGeneratorDialog, SpecialPracticePage
from english_typing_trainer.ui.statistics_page import StatisticsPage
from english_typing_trainer.ui.theme import apply_theme

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
SIZES = [(1280, 720), (1500, 1000), (2560, 1360), (1280, 720)]


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, tmp_path):
    context = build_app_context(data_dir=tmp_path / "data")
    window = MainWindow(context)
    window.show()
    try:
        yield window
    finally:
        window.close()
        context.database.close()


def _settle():
    # Scrollbars can change available width and trigger another layout pass.
    for _ in range(3):
        QApplication.processEvents()


def _reachable(page, widget):
    top = widget.mapTo(page.widget(), QPoint()).y()
    page.verticalScrollBar().setValue(top - (page.viewport().height() - widget.height()) // 2)
    _settle()
    assert page.horizontalScrollBar().maximum() == 0
    viewport = page.viewport()
    assert viewport.rect().contains(QRect(widget.mapTo(viewport, QPoint()), widget.size()))
    if isinstance(widget, QPushButton):
        assert widget.size().expandedTo(widget.minimumSizeHint()) == widget.size()
    window = page.window()
    inset = widget.rect().adjusted(5, 5, -5, -5)
    assert inset.isValid()
    for point in (inset.topLeft(), inset.center(), inset.bottomRight()):
        hit = window.childAt(widget.mapTo(window, point))
        assert hit is widget or (hit is not None and widget.isAncestorOf(hit))
    return widget.mapTo(window, inset.center())


def test_dashboard_links_counts_and_ranges(window):
    w = window
    w.context.vocabulary_learning_service.collect("sample", sentence="See this sample.")
    w.vocabulary_page.save_sentence("One short sentence.")
    w.home_page.special_card.action_button.click()
    hub = w.special_practice_page
    _settle()
    assert not hub.preview_card.isVisible() and not hub.saved_card.isVisible()
    assert [b.count.text() for b in hub.collections.values()] == ["1 个词", "1 句", "0 篇"]
    for key, button in hub.collections.items():
        button.click()
        _settle()
        assert w.vocabulary_page.isVisible() and w.vocabulary_page.current_section() == key
        assert w.nav_buttons[w.PAGE_SPECIAL_PRACTICE].property("active") == "true"
        w.page_back.click()
        assert hub.isVisible()
    w.nav_buttons[w.PAGE_STATISTICS].click()
    for size in SIZES:
        w.resize(*size)
        for option in ("month", "all", "week"):
            w.study_overview.period.button(option).click()
            _settle()
            overview = w.study_overview
            assert len(overview.chart.days) == min(31, overview.data.days)
            assert overview.period.value() == option
            _reachable(overview, overview.details)
            _reachable(overview, overview.chart)
            for label in overview.outcomes:
                _reachable(overview, label)


def test_all_days_chart_keeps_daily_resolution_without_overlap(window):
    from datetime import datetime
    from english_typing_trainer.models.learning import LearningEvent
    now = datetime.now()
    window.context.learning_repository.save_events([
        LearningEvent("typing_activity", 900, now - timedelta(days=40)),
        LearningEvent("typing_activity", 456, now),
    ])
    window._show_statistics()
    view = window.study_overview
    view.period.button("all").click()
    recent = view.chart.days
    view.previous.click()
    earlier = view.chart.days
    assert len(earlier) + len(recent) == 41
    assert earlier[-1][0] + timedelta(days=1) == recent[0][0]
    assert earlier[0][1] == 900 and recent[-1][1] == 456
    view.next.click()
    assert view.chart.days == recent


def test_special_practice_actions_are_clickable_after_resizing(window, monkeypatch):
    page = window.special_practice_page
    window.context.special_practice_service.add_vocabulary_word("check")
    window.nav_buttons[window.PAGE_SPECIAL_PRACTICE].click()
    opened = []

    def generate(dialog):
        opened.append(dialog.payload()["mode"])
        return int(opened[-1] == "vocabulary_review")

    monkeypatch.setattr(PracticeGeneratorDialog, "exec", generate)
    for size in SIZES:
        window.resize(*size)
        _settle()
        assert window.size().toTuple() == size
        _reachable(page, page.today_review_button)
        buttons = [b for b in page.findChildren(QPushButton) if b.text() == "开始"]
        opened.clear()
        for button in buttons:
            pos = _reachable(page, button)
            QTest.mouseClick(window.windowHandle(), Qt.LeftButton, Qt.NoModifier, pos)
        assert len(opened) == 3 and set(opened) == set(page.entry_cards)
        page.collections["words"].click()
        _settle()
        window.vocabulary_page.generate_words.click()
        _settle()
        assert opened[-1] == "vocabulary_review"
        if not page.saved_button.isChecked():
            page.saved_button.click()
        _settle()
        assert page.preview.toPlainText() == "check"
        for widget in (page.preview, page.start_preview_button, page.refresh_button,
                       page.saved_sets, page.start_saved_button):
            _reachable(page, widget)
    for button in (page.start_preview_button, page.start_saved_button):
        page.saved_sets.setCurrentRow(0)
        pos = _reachable(page, button)
        QTest.mouseClick(window.windowHandle(), Qt.LeftButton, Qt.NoModifier, pos)
        assert window.stack.currentWidget() is window.practice_view
        assert window.practice_view.session.content == "check"
        window._leave_practice_view()


def test_statistics_trends_and_error_lists_are_reachable(window):
    page = window.statistics_page
    window.nav_buttons[window.PAGE_STATISTICS].click()
    window.study_overview.details.click()
    for _ in range(3):
        page.populate_trends([])
    assert page.wpm_chart["chart"].title().count("暂无数据") == 1
    rows = [
        dict(date=(date(2025, 1, 1) + timedelta(days=i)).isoformat(),
             average_wpm=30 + i % 20, average_accuracy=95, active_minutes=20)
        for i in range(370)
    ]
    page.populate_trends(rows)
    charts = [bundle["view"] for bundle in (page.wpm_chart, page.accuracy_chart, page.minutes_chart)]
    for size in SIZES:
        window.resize(*size)
        _settle()
        assert window.size().toTuple() == size
        for widget in (*page.metric_labels.values(), page.trend_range, page.error_range, *charts,
                       page.character_list, page.combination_list, page.word_list, page.type_list):
            _reachable(page, widget)
        rects = [QRect(view.mapTo(page.widget(), QPoint()), view.size()) for view in charts]
        assert all(not a.intersects(b) for a, b in combinations(rects, 2))
        for view in charts:
            series = view.chart().series()[0]
            assert series.count() == 370 and series.at(369).x() == 369
            dates = view.chart().axes(Qt.Horizontal)[0].categoriesLabels()
            assert (dates[0], dates[-1]) == (rows[0]["date"], rows[-1]["date"])
            assert 2 <= len(dates) < len(rows)
    bar = page.verticalScrollBar()
    bar.setValue(0)
    page.trend_range.clearFocus()
    pos = _reachable(page, page.trend_range)
    before = bar.value()
    selection = page.trend_range.currentIndex()
    QTest.wheelEvent(window.windowHandle(), pos, QPoint(0, -120))
    _settle()
    assert bar.value() > before and page.trend_range.currentIndex() == selection


def test_statistics_wheel_over_chart_reaches_analysis(window):
    window.resize(1280, 720)
    window.nav_buttons[window.PAGE_STATISTICS].click()
    window.study_overview.details.click()
    page = window.statistics_page
    page.populate_trends([dict(date="2026-05-12", average_wpm=25, average_accuracy=97, active_minutes=15)])
    _settle()
    chart = page.wpm_chart["view"]
    assert chart.chart().series()[0].pointsVisible()
    pos = chart.mapTo(window, chart.rect().center())
    bar = page.verticalScrollBar()
    assert bar.value() == 0 < bar.maximum()
    for _ in range(40):
        QTest.wheelEvent(window.windowHandle(), pos, QPoint(0, -120))
        _settle()
        if bar.value() == bar.maximum():
            break
    assert bar.value() == bar.maximum()
    last = page.type_list
    assert page.viewport().rect().contains(QRect(last.mapTo(page.viewport(), QPoint()), last.size()))


@pytest.mark.parametrize("page_class", [SpecialPracticePage, StatisticsPage])
def test_narrow_page_scrolls_without_horizontal_clipping(app, page_class):
    page = page_class()
    apply_theme(page, "dark")
    page.resize(520, 460)
    if isinstance(page, SpecialPracticePage):
        page.set_preview("check", "已生成一组练习，可以从下面的预览开始。" * 3)
    page.show()
    try:
        _settle()
        assert page.width() == 520 and page.verticalScrollBar().maximum() > 0
        if isinstance(page, SpecialPracticePage):
            widgets = [b for b in page.findChildren(QPushButton) if b.isVisible()]
        else:
            widgets = [*page.metric_labels.values(), page.trend_range, page.error_range, page.type_list]
        for widget in widgets:
            _reachable(page, widget)
        for label in page.findChildren(QLabel):
            if label.isVisible() and label.wordWrap():
                assert label.height() >= label.heightForWidth(label.width())
    finally:
        page.close()
