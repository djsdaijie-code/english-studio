from __future__ import annotations

from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QScrollArea, QVBoxLayout, QWidget


class _CardGrid(QGridLayout):
    def __init__(self, cards: list[QWidget], min_width: int, columns: tuple[int, ...]) -> None:
        super().__init__()
        self.setSpacing(14)
        self.cards = cards
        self.min_width = min_width
        self.columns = columns
        self.current_columns = 0

    def arrange(self, width: int) -> None:
        fits = (width + self.spacing()) // (self.min_width + self.spacing())
        count = max((n for n in self.columns if n <= fits), default=1)
        if count == self.current_columns:
            return
        for card in self.cards:
            self.removeWidget(card)
        for column in range(max(count, self.current_columns)):
            self.setColumnStretch(column, int(column < count))
        for index, card in enumerate(self.cards):
            self.addWidget(card, index // count, index % count)
        self.current_columns = count


class ScrollablePage(QScrollArea):
    """Let the page scroll vertically when the cards no longer fit the window."""

    def __init__(self, title: str, description: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._grids: list[_CardGrid] = []
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        body = QWidget()
        self.content_layout = QVBoxLayout(body)
        self.content_layout.setContentsMargins(24, 18, 24, 20)
        self.content_layout.setSpacing(16)
        self.setWidget(body)

        if not title and not description:
            return
        heading = QVBoxLayout()
        heading.setSpacing(4)
        name = QLabel(title)
        name.setProperty("role", "page-title")
        subtitle = QLabel(description)
        subtitle.setProperty("role", "subtitle")
        subtitle.setWordWrap(True)
        heading.addWidget(name)
        heading.addWidget(subtitle)
        self.content_layout.addLayout(heading)

    def card_grid(
        self, cards: list[QWidget], min_width: int, columns: tuple[int, ...], *, stretch: int = 0,
    ) -> QGridLayout:
        grid = _CardGrid(cards, min_width, columns)
        self._grids.append(grid)
        self.content_layout.addLayout(grid, stretch)
        self._arrange_cards()
        return grid

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange_cards()

    def _arrange_cards(self) -> None:
        # Reserve a scrollbar even when hidden so crossing a breakpoint doesn't
        # toggle the scrollbar and repeatedly change the column count.
        margins = self.content_layout.contentsMargins()
        width = self.width() - self.verticalScrollBar().sizeHint().width() - margins.left() - margins.right()
        for grid in self._grids:
            grid.arrange(width)
