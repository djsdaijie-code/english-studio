"""One word, with independent review actions for each meaning."""
from datetime import datetime

from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QSizePolicy, QVBoxLayout, QWidget)


class SensePanel(QFrame):
    changed = Signal(int, bool)
    closed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("Card")
        self.setMinimumHeight(110)
        self._preferred_height = 220
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 6, 12, 8)
        layout.setSpacing(3)
        top = QHBoxLayout()
        self.title = QLabel()
        self.title.setTextFormat(Qt.PlainText)
        self.title.setStyleSheet("font-size:17px;font-weight:600;")
        top.addWidget(self.title)
        top.addSpacing(14)
        hint = QLabel("拼写共享，词义分别复习")
        hint.setProperty("role", "subtitle")
        top.addWidget(hint)
        top.addStretch()
        close = QPushButton("收起  ∧")
        close.setProperty("variant", "ghost")
        close.clicked.connect(self.closed)
        top.addWidget(close)
        layout.addLayout(top)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout.addWidget(self.area)
        self.hide()

    def sizeHint(self):
        return QSize(540, self._preferred_height)

    def fill(self, row):
        if not row:
            self.hide()
            return
        self.title.setText(f'{row["display_word"]}    ·    {row["sense_count"]} 个词义')
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(0)
        selected = {s.context_id for s in row["selected_sources"]}
        for i, sense in enumerate(row["senses"]):
            if i:
                line = QFrame()
                line.setFrameShape(QFrame.HLine)
                line.setFixedHeight(1)
                line.setStyleSheet("background:rgba(108,154,127,50);border:0;")
                layout.addWidget(line)
            layout.addLayout(self._sense_row(sense, selected))
        layout.addStretch()
        self._preferred_height = min(288, 62 + layout.sizeHint().height())
        previous = self.area.takeWidget()
        if previous:
            previous.hide()
            previous.deleteLater()
        self.area.setWidget(content)
        self.updateGeometry()
        self.show()

    def _sense_row(self, sense, selected):
        line = QHBoxLayout()
        line.setContentsMargins(6, 5, 2, 5)
        line.setSpacing(12)
        word = sense.sample
        gloss = QLabel(" ".join(filter(None, (word.pos, word.meaning or "待补义"))))
        gloss.setTextFormat(Qt.PlainText)
        gloss.setWordWrap(True)
        gloss.setStyleSheet("font-size:16px;font-weight:600")
        gloss.setFixedWidth(124)
        line.addWidget(gloss)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        example, origin = QLabel(), QLabel()
        origin.setProperty("role", "subtitle")
        for label in (example, origin):
            label.setWordWrap(True)
            label.setTextFormat(Qt.PlainText)
            label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            texts.addWidget(label)
        line.addLayout(texts, 1)
        sources = sorted(sense.sources, key=lambda s: (s.context_id not in selected, not s.text))
        cycle = QPushButton()
        if len(sources) > 1:
            line.addWidget(cycle)
            cycle.setProperty("variant", "ghost")
            cycle.setToolTip("切换例句与来源")
        index = -1

        def show_next():
            nonlocal index
            index = (index + 1) % len(sources)
            source = sources[index]
            example.setText(source.text or "暂无原句")
            example.setToolTip(source.translation)
            origin.setText(source.label)
            cycle.setText(f"{index+1}/{len(sources)}  ›")

        show_next()
        cycle.clicked.connect(show_next)
        status = QVBoxLayout()
        status.setSpacing(1)
        badge = QLabel(sense.status)
        badge.setAlignment(Qt.AlignCenter)
        badge.setFixedWidth(94)
        badge.setProperty("role", "subtitle" if not sense.reviewed and not sense.mastered else "section-title")
        status.addWidget(badge)
        if sense.reviewed and sense.due and not sense.mastered:
            date = datetime.fromisoformat(sense.due).astimezone()
            due = QLabel("已到期" if date <= datetime.now().astimezone() else date.strftime("下次 %m/%d"))
            due.setToolTip(date.strftime("%Y-%m-%d %H:%M"))
            due.setAlignment(Qt.AlignCenter)
            due.setProperty("role", "subtitle")
            status.addWidget(due)
        line.addLayout(status)
        action = QPushButton("恢复复习" if sense.mastered else "标为已掌握")
        action.setAccessibleName(action.text() + " " + gloss.text())
        action.setProperty("variant", "home-outline")
        action.setToolTip("仅同步所有单词本里的这个意思")
        action.setMinimumWidth(110)
        action.clicked.connect(lambda: self.changed.emit(sense.anchor, not sense.mastered))
        line.addWidget(action)
        return line
