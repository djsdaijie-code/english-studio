from __future__ import annotations

from PySide6.QtCharts import QCategoryAxis, QChart, QChartView, QLineSeries, QValueAxis
from PySide6.QtCore import QEvent, QMargins, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from english_typing_trainer.ui.controls import ChoiceBox
from english_typing_trainer.ui.scrollable_page import ScrollablePage


class _RangeCombo(ChoiceBox):
    def wheelEvent(self, event) -> None:
        # Scrolling down to the charts must not silently change the selected period.
        event.ignore()


class _TrendView(QChartView):
    """Keep every observation, spacing the date labels for the visible plot."""

    def __init__(self, chart: QChart) -> None:
        super().__init__(chart)
        self.setObjectName("Card")
        self.dates: list[str] = []
        # The last cross-year tick is centred over its data point.
        chart.setMargins(QMargins(6, 8, 38, 8))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)

    def set_empty(self, empty: bool) -> None:
        self.setMinimumHeight(64 if empty else 244)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Maximum if empty else QSizePolicy.Policy.Expanding,
        )

    def sizeHint(self) -> QSize:
        # QGraphicsView normally suggests its previous scene size after a resize.
        return QSize(460, self.minimumHeight())

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self.update_chart_colors()

    def update_chart_colors(self) -> None:
        foreground = self.palette().windowText().color()
        for series in self.chart().series():
            series.setColor(QColor("#50c878" if foreground.lightness() > 128 else "#008453"))
        grid = QColor(foreground)
        grid.setAlpha(38)
        self.chart().setTitleBrush(foreground)
        for axis in self.chart().axes():
            axis.setLabelsColor(foreground)
            axis.setTitleBrush(foreground)
            axis.setGridLineColor(grid)
            axis.setLinePenColor(grid)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.update_date_labels()

    def update_date_labels(self) -> None:
        if not self.dates:
            return
        axis = self.chart().axes(Qt.Orientation.Horizontal)[0]
        count = len(self.dates)
        show_year = self.dates[0][:4] != self.dates[-1][:4]
        label_width = 100 if show_year else 65
        ticks = min(count, max(2, (self.width() - 140) // label_width))
        indices = [round(i * (count - 1) / max(1, ticks - 1)) for i in range(ticks)]
        labels = [self.dates[i] if show_year else self.dates[i][5:] for i in indices]
        if axis.categoriesLabels() == labels:
            return
        for old in axis.categoriesLabels():
            axis.remove(old)
        axis.setStartValue(-1)
        for label, index in zip(labels, indices):
            axis.append(label, index)
        axis.setRange(-0.5, count - 0.5)


class StatisticsPage(ScrollablePage):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("学习统计", "把最近练习时长、速度和错误趋势放在一起查看。", parent)
        metrics = []
        self.metric_labels: dict[str, QLabel] = {}
        metric_specs = [
            ("today_practice_sessions", "今日练习"),
            ("total_practice_seconds", "累计时长"),
            ("average_wpm", "平均 WPM"),
            ("average_accuracy", "平均正确率"),
            ("current_streak_days", "当前连续天数"),
            ("completed_sessions", "累计完成"),
            ("highest_effective_wpm", "最高有效 WPM"),
            ("due_vocabulary_words", "今日待复习"),
        ]
        for key, title_text in metric_specs:
            card = QFrame()
            card.setObjectName("MetricCard")
            card.setMinimumHeight(96)
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(18, 16, 18, 16)
            card_layout.setSpacing(8)
            title_label = QLabel(title_text)
            title_label.setProperty("role", "metric-title")
            value_label = QLabel("-")
            value_label.setProperty("role", "metric-value")
            value_label.setMinimumHeight(38)
            card_layout.addWidget(title_label)
            card_layout.addWidget(value_label)
            self.metric_labels[key] = value_label
            metrics.append(card)
        self.metrics_layout = self.card_grid(metrics, 200, (8, 4, 2))

        self.trend_range = _RangeCombo()
        self.trend_range.addItem("最近 7 天", "7d")
        self.trend_range.addItem("最近 30 天", "30d")
        self.trend_range.addItem("最近 90 天", "90d")
        self.trend_range.addItem("全部", "all")
        self.error_range = _RangeCombo()
        self.error_range.addItem("最近 7 天", "7d")
        self.error_range.addItem("最近 30 天", "30d")
        self.error_range.addItem("全部", "all")
        layout = self.content_layout
        layout.addLayout(self._section_header("练习趋势", "趋势范围", self.trend_range))

        self.wpm_chart = self._build_chart("每日平均 WPM", "WPM")
        self.accuracy_chart = self._build_chart("每日平均正确率", "%")
        self.minutes_chart = self._build_chart("每日练习时长", "分钟")
        views = [bundle["view"] for bundle in (self.wpm_chart, self.accuracy_chart, self.minutes_chart)]
        self.card_grid(views, 460, (3,), stretch=3)

        layout.addLayout(self._section_header("错误分析", "错误范围", self.error_range))
        analysis_cards = []
        self.character_list = QListWidget()
        self.combination_list = QListWidget()
        self.word_list = QListWidget()
        self.type_list = QListWidget()
        for title_text, widget in (
            ("最高频错误字符", self.character_list),
            ("常见字符混淆", self.combination_list),
            ("高频错误单词", self.word_list),
            ("错误类型分布", self.type_list),
        ):
            card = QFrame()
            card.setObjectName("Card")
            box = QVBoxLayout(card)
            box.setContentsMargins(16, 16, 16, 16)
            label = QLabel(title_text)
            label.setProperty("role", "page-title")
            label.setStyleSheet("font-size: 16px;")
            widget.setMinimumHeight(146)
            widget.setWordWrap(True)
            widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            widget.setSpacing(3)
            box.addWidget(label)
            box.addWidget(widget)
            analysis_cards.append(card)
        self.card_grid(analysis_cards, 225, (4, 2), stretch=2)

    @staticmethod
    def _section_header(title: str, name: str, combo: ChoiceBox) -> QHBoxLayout:
        row = QHBoxLayout()
        heading = QLabel(title)
        heading.setProperty("role", "section-title")
        row.addWidget(heading)
        row.addStretch()
        combo.setAccessibleName(name)
        row.addWidget(combo)
        return row

    def populate_overview(self, overview: dict[str, object]) -> None:
        self._set_metric("today_practice_sessions", f"{overview['today_practice_sessions']} 次")
        self._set_metric("total_practice_seconds", f"{overview['total_practice_seconds'] / 3600:.1f} 小时")
        self._set_metric("average_wpm", "-" if overview["average_wpm"] is None else f"{overview['average_wpm']:.1f}")
        self._set_metric(
            "average_accuracy",
            "-" if overview["average_accuracy"] is None else f"{overview['average_accuracy']:.1f}%",
        )
        self._set_metric("current_streak_days", f"{overview['current_streak_days']} 天")
        self._set_metric("completed_sessions", str(overview["completed_sessions"]))
        self._set_metric(
            "highest_effective_wpm",
            "-" if overview["highest_effective_wpm"] is None else f"{overview['highest_effective_wpm']:.1f}",
        )
        self._set_metric("due_vocabulary_words", str(overview["due_vocabulary_words"]))

    def populate_trends(self, trend_rows: list[dict[str, object]]) -> None:
        self._update_chart(self.wpm_chart, trend_rows, "average_wpm", decimals=1)
        self._update_chart(self.accuracy_chart, trend_rows, "average_accuracy", decimals=1)
        self._update_chart(self.minutes_chart, trend_rows, "active_minutes", decimals=1)

    def populate_error_analysis(self, analysis: dict[str, list[dict[str, object]]]) -> None:
        self._fill_list(self.character_list, [f"{row['expected_character']} · {row['error_count']} 次" for row in analysis["characters"]])
        self._fill_list(
            self.combination_list,
            [f"{row['expected_character']} -> {row['actual_character']} · {row['error_count']} 次" for row in analysis["combinations"]],
        )
        self._fill_list(self.word_list, [f"{row['target_word']} · {row['error_count']} 次" for row in analysis["words"]])
        self._fill_list(
            self.type_list,
            [f"{row['error_type']} · {row['error_count']} 次（{row['percentage']:.1f}%）" for row in analysis["types"]],
        )

    def _set_metric(self, key: str, value: str) -> None:
        self.metric_labels[key].setText(value)

    def _fill_list(self, widget: QListWidget, lines: list[str]) -> None:
        widget.clear()
        if not lines:
            widget.addItem(QListWidgetItem("暂无数据"))
            return
        for line in lines[:20]:
            widget.addItem(QListWidgetItem(line))

    def _build_chart(self, title: str, axis_title: str) -> dict[str, object]:
        chart = QChart()
        chart.setTitle(title)
        font = chart.titleFont()
        font.setPixelSize(15)
        font.setBold(True)
        chart.setTitleFont(font)
        chart.legend().hide()
        chart.setBackgroundVisible(False)
        chart.setPlotAreaBackgroundVisible(False)
        view = _TrendView(chart)
        view.set_empty(True)
        return {"chart": chart, "view": view, "axis_title": axis_title, "title": title}

    def _update_chart(self, chart_bundle: dict[str, object], rows: list[dict[str, object]], key: str, *, decimals: int) -> None:
        chart: QChart = chart_bundle["chart"]
        view: _TrendView = chart_bundle["view"]
        view.dates = []
        chart.removeAllSeries()
        for axis in chart.axes():
            axis.setVisible(False)
            chart.removeAxis(axis)
            axis.deleteLater()

        meaningful = any((row.get(key, 0.0) or 0.0) > 0 for row in rows)
        view.set_empty(not meaningful)
        if not meaningful:
            chart.setTitle(f"{chart_bundle['title']}（暂无数据）")
            view.update_chart_colors()
            return

        chart.setTitle(chart_bundle["title"])
        series = QLineSeries()
        series.setPointsVisible(len(rows) == 1)
        max_value = 0.0
        for index, row in enumerate(rows):
            value = float(row.get(key, 0.0) or 0.0)
            series.append(index, value)
            max_value = max(max_value, value)
        chart.addSeries(series)

        axis_x = QCategoryAxis()
        axis_x.setLabelsPosition(QCategoryAxis.AxisLabelsPosition.AxisLabelsPositionOnValue)
        axis_x.setTruncateLabels(False)
        font = axis_x.labelsFont()
        font.setPixelSize(12)
        axis_x.setLabelsFont(font)
        axis_y = QValueAxis()
        axis_y.setTitleText(str(chart_bundle["axis_title"]))
        axis_y.setLabelFormat(f"%.{decimals}f")
        axis_y.setRange(0.0, 100.0 if key == "average_accuracy" else max_value * 1.15)
        axis_y.setTickCount(5)

        chart.addAxis(axis_x, Qt.AlignmentFlag.AlignBottom)
        chart.addAxis(axis_y, Qt.AlignmentFlag.AlignLeft)
        series.attachAxis(axis_x)
        series.attachAxis(axis_y)
        view.dates = [str(row["date"]) for row in rows]
        view.update_date_labels()
        view.update_chart_colors()
