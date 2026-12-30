from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QSignalBlocker, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMenu, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from english_typing_trainer.services.article_shelf import ArticleShelf, Entry, Progress
from english_typing_trainer.ui.article_art import Cover, EntryCard, document_icon, thumbnail
from english_typing_trainer.ui.controls import ChoiceBox
from english_typing_trainer.ui.navigation_icons import navigation_icon
from english_typing_trainer.ui.segmented_control import SegmentedControl

MODES = {
    "typing": ("英文跟打", "逐句学习或连续练习", "导入 TXT", "upload", "跟打"),
    "reading": ("英文精读", "逐句翻译，收藏生词", "粘贴英文", "clipboard", "精读"),
    "chinese": ("中文打字", "粘贴整篇中文练习", "粘贴中文", "clipboard", "练习"),
}


def _when(stamp):
    if not stamp:
        return "未开始"
    now = datetime.now()
    days = (now.date() - stamp.date()).days
    if days == 0:
        return "刚刚" if (now - stamp).total_seconds() < 60 else stamp.strftime("今天 %H:%M")
    if days == 1:
        return "昨天"
    return f"{days} 天前" if 1 < days < 7 else stamp.strftime("%Y-%m-%d")


def _action(p: Progress):
    if p.done:
        return "重新精读" if p.mode == "reading" else "再练一次"
    return ("继续" if p.stamp or p.position else "开始") + MODES[p.mode][-1]


def _description(p):
    return f"{MODES[p.mode][0]}  ·  {_when(p.stamp)}"


def _numbers(p, total=0):
    unit = {"typing": "字符", "reading": "句", "chinese": "字"}[p.mode]
    return f"{p.position:,} / {p.total or total:,} {unit}"


def _label(text, size, bold=False, muted=False):
    label = QLabel(text)
    label.setTextFormat(Qt.PlainText)
    if muted:
        label.setProperty("role", "subtitle")
    label.setStyleSheet(f"font-size:{size}px;font-weight:{700 if bold else 400};")
    return label


def _search():
    search = QLineEdit()
    search.setPlaceholderText("搜索文章")
    search.setClearButtonEnabled(True)
    search.addAction(navigation_icon("search", "#71857a"), QLineEdit.LeadingPosition)
    return search


def _list():
    listing = QListWidget()
    listing.setObjectName("ArticleRows")
    listing.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    listing.setUniformItemSizes(True)
    listing.setResizeMode(QListWidget.ResizeMode.Adjust)
    return listing


def _add_row(listing, row, key, height):
    item = QListWidgetItem()
    item.setData(Qt.UserRole, key)
    item.setData(Qt.AccessibleTextRole, row.accessibleName())
    item.setSizeHint(QSize(0, height))
    listing.addItem(item)
    listing.setItemWidget(item, row)


def _bar():
    bar = QProgressBar()
    bar.setObjectName("StudyProgress")
    bar.setFixedHeight(9)
    bar.setTextVisible(False)
    return bar


def _more():
    button = QPushButton("•••")
    button.setObjectName("ArticleMenu")
    button.setAccessibleName("更多操作")
    button.setFixedSize(42, 36)
    return button


class ArticleTitle(QPushButton):
    def __init__(self, title):
        super().__init__()
        self.setObjectName("ArticleTitle")
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setToolTip(title)
        self.setAccessibleName(title)
        self.title = title

    def resizeEvent(self, event):
        super().resizeEvent(event)
        text = self.fontMetrics().elidedText(self.title, Qt.ElideRight, max(1, self.width()-8))
        self.setText(text.replace("&", "&&"))


class ArticleRow(QFrame):
    def __init__(self, entry, progress, icon, primary):
        super().__init__()
        self.setAccessibleName(entry.article.title)
        self.setObjectName("ArticleRow")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(13, 6, 2, 6)
        layout.setSpacing(18)
        badge = QLabel()
        badge.setPixmap(icon)
        layout.addWidget(badge)
        description = QVBoxLayout()
        description.setSpacing(0)
        self.title = ArticleTitle(entry.article.title)
        description.addWidget(self.title)
        description.addWidget(_label(_description(progress), 15, muted=True))
        layout.addLayout(description, 5)
        status = QVBoxLayout()
        status.setSpacing(6)
        if progress.done or not (progress.stamp or progress.position):
            if progress.done:
                completed = QHBoxLayout()
                mark = QLabel()
                mark.setPixmap(navigation_icon("check", "#ffffff", 15).pixmap(15, 15))
                mark.setFixedSize(20, 20)
                mark.setAlignment(Qt.AlignCenter)
                mark.setStyleSheet("background:#158138;border-radius:10px;")
                completed.addWidget(mark)
                label = _label("已完成", 16, True)
                label.setObjectName("FinishedArticle")
                completed.addWidget(label, 1)
                status.addLayout(completed)
            else:
                status.addWidget(_label("未开始", 16, muted=True))
        else:
            status.addStretch()
            status.addWidget(_label(_numbers(progress), 16))
            bar = _bar()
            bar.setRange(0, max(progress.total, 1))
            bar.setValue(progress.position)
            status.addWidget(bar)
            status.addStretch()
        layout.addLayout(status, 4)
        layout.addStretch(1)
        self.resume = QPushButton(_action(progress))
        self.resume.setFixedWidth(132)
        self.resume.setProperty("variant", "primary" if primary else "home-outline")
        self.resume.setStyleSheet("font-size:17px;font-weight:600;")
        self.more = _more()
        layout.addWidget(self.resume)
        layout.addWidget(self.more)


class ArticleList(QWidget):
    open_detail = Signal(int, str)
    launch = Signal(int, str, bool)
    add = Signal(str)
    manage = Signal(int, object)

    def __init__(self):
        super().__init__()
        self.entries = {}
        self.icons = {mode: document_icon(mode) for mode in MODES}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(15)
        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.actions = {}
        for mode, (name, description, action, icon, _) in MODES.items():
            card = EntryCard(mode)
            column = QVBoxLayout(card)
            column.setContentsMargins(20, 12, 0, 12)
            column.setSpacing(5)
            column.addStretch()
            column.addWidget(_label(name, 27, True))
            column.addWidget(_label(description, 16))
            column.addSpacing(11)
            button = QPushButton(navigation_icon(icon), action)
            button.setObjectName("ArticleImport")
            button.setIconSize(QSize(20, 20))
            button.clicked.connect(lambda checked=False, m=mode: self.add.emit(m))
            column.addWidget(button, 0, Qt.AlignLeft)
            column.addStretch()
            cards.addWidget(card, 1)
            self.actions[mode] = button
        layout.addLayout(cards, 2)
        panel = QFrame()
        panel.setObjectName("Card")
        body = QVBoxLayout(panel)
        body.setContentsMargins(17, 14, 17, 10)
        body.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(13)
        top.addWidget(_label("我的文章", 23, True))
        self.count = _label("0", 17, True)
        self.count.setObjectName("ArticleCount")
        top.addWidget(self.count)
        top.addStretch(1)
        self.search = _search()
        self.search.setFixedWidth(260)
        top.addWidget(self.search)
        self.sort = ChoiceBox()
        self.sort.addItems(["最近学习", "最近导入", "标题排序"])
        self.sort.setFixedWidth(142)
        top.addWidget(self.sort)
        body.addLayout(top)
        self.filters = SegmentedControl([("全部", "all")] + [(v[0], k) for k,v in MODES.items()])
        self.filters.setObjectName("ArticleFilters")
        self.filters.button("all").setMinimumWidth(74)
        self.filters.set_value("all")
        body.addWidget(self.filters, 0, Qt.AlignLeft)
        self.rows = _list()
        self.rows.setSelectionMode(QAbstractItemView.NoSelection)
        self.empty = _label("", 17, muted=True)
        self.empty.setAlignment(Qt.AlignCenter)
        body.addWidget(self.rows, 1)
        body.addWidget(self.empty, 1)
        layout.addWidget(panel, 5)
        self.search.textChanged.connect(self.refresh)
        self.sort.currentIndexChanged.connect(self.refresh)
        self.filters.value_changed.connect(self.refresh)
        self.rows.itemActivated.connect(self._activate)

    def _activate(self, item):
        entry = self.entries[item.data(Qt.UserRole)]
        self.open_detail.emit(entry.article.id, entry.progress(self.filters.value()).mode)

    def refresh(self):
        scope = self.filters.value()
        query = self.search.text().strip().casefold()
        rows = [e for e in self.entries.values() if query in e.article.title.casefold() and (
            scope == "all" or scope == e.typing.mode or (scope == "reading" and e.reading)
        )]
        if self.sort.currentIndex() == 2:
            rows.sort(key=lambda e: e.article.title.casefold())
        else:
            rows.sort(key=lambda e: (e.article.imported_at.timestamp(), e.article.id), reverse=True)
            if self.sort.currentIndex() == 0:
                rows.sort(key=lambda e: e.progress(scope).stamp or datetime.min, reverse=True)
        self.count.setText(str(len(rows)))
        self.empty.setText("没有找到文章，试试其他关键词或分类。" if self.entries else "从上方导入或粘贴第一篇文章。")
        self.empty.setVisible(not rows)
        self.rows.setVisible(bool(rows))
        self.rows.clear()
        for i, entry in enumerate(rows):
            p = entry.progress(scope)
            row = ArticleRow(entry, p, self.icons[p.mode], i == 0)
            key = entry.article.id
            row.title.clicked.connect(lambda checked=False, k=key, m=p.mode: self.open_detail.emit(k, m))
            row.resume.clicked.connect(lambda checked=False, k=key, state=p: self.launch.emit(k, state.mode, state.done))
            row.more.clicked.connect(lambda checked=False, k=key, b=row.more: self.manage.emit(k, b))
            _add_row(self.rows, row, key, 76)


class Bookshelf(QWidget):
    launch = Signal(int, str, bool)
    add = Signal(str)
    manage = Signal(int, object)
    selected = Signal(int)

    def __init__(self, service: ArticleShelf, preview, practice_control):
        super().__init__()
        self.service = service
        self.entries = {}
        self.entry = None
        self.mode = ""
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 15, 14, 15)
        layout.setSpacing(10)
        panel = QFrame()
        panel.setObjectName("Card")
        left = QVBoxLayout(panel)
        left.setContentsMargins(12, 14, 12, 12)
        left.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(_label("我的文章", 21, True))
        self.count = _label("0", 16, True)
        self.count.setObjectName("FinishedArticle")
        top.addWidget(self.count)
        top.addStretch()
        new = QPushButton("＋ 添加文章")
        new.setProperty("variant", "home-outline")
        menu = QMenu(new)
        for mode, (title, _, action, _, _) in MODES.items():
            menu.addAction(f"{title} · {action}", lambda checked=False, m=mode: self.add.emit(m))
        new.setMenu(menu)
        top.addWidget(new)
        left.addLayout(top)
        self.search = _search()
        left.addWidget(self.search)
        self.filters = SegmentedControl([("全部", "all"), ("英文", "english"), ("中文", "chinese")])
        self.filters.setObjectName("OverviewPeriod")
        for key in ("all", "english", "chinese"):
            self.filters.button(key).setMinimumWidth(60)
        self.filters.set_value("all")
        left.addWidget(self.filters)
        self.rows = _list()
        self.rows.setSelectionMode(QAbstractItemView.SingleSelection)
        self.empty = _label("没有匹配的文章", 15, muted=True)
        self.empty.setAlignment(Qt.AlignCenter)
        left.addWidget(self.rows, 1)
        left.addWidget(self.empty, 1)
        layout.addWidget(panel, 33)
        self.right = QStackedWidget()
        layout.addWidget(self.right, 67)
        detail = QFrame()
        detail.setObjectName("Card")
        self.right.addWidget(detail)
        self.right.addWidget(preview)
        blank = _label("请从左侧选择文章，或添加一篇新文章。", 16, muted=True)
        blank.setAlignment(Qt.AlignCenter)
        self.right.addWidget(blank)
        body = QVBoxLayout(detail)
        body.setContentsMargins(13, 13, 13, 16)
        body.setSpacing(12)
        self.cover = Cover()
        self.cover.setObjectName("ArticleCover")
        cover_top = QHBoxLayout(self.cover)
        self.more = _more()
        self.more.setObjectName("CoverMenu")
        self.more.clicked.connect(lambda: self.manage.emit(self.entry.article.id, self.more))
        cover_top.addStretch()
        cover_top.addWidget(self.more, 0, Qt.AlignTop)
        body.addWidget(self.cover, 3)
        modes = QHBoxLayout()
        self.modes = SegmentedControl([("英文精读", "reading"), ("英文跟打", "typing")])
        self.modes.setObjectName("ArticleModes")
        for key in ("typing", "reading"):
            button = self.modes.button(key)
            button.setIcon(navigation_icon(key))
            button.setIconSize(QSize(21, 21))
        self.chinese = _label("中文打字  ·  整篇练习", 17, True)
        modes.addWidget(self.modes)
        modes.addWidget(self.chinese)
        modes.addStretch()
        self.position = _label("", 16)
        modes.addWidget(self.position)
        body.addLayout(modes)
        self.bar = _bar()
        body.addWidget(self.bar)
        self.practice = practice_control
        body.addWidget(self.practice, 0, Qt.AlignLeft)
        self.context = QScrollArea()
        self.context.setObjectName("ExcerptScroll")
        self.context.setWidgetResizable(True)
        self.context.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("Excerpt")
        quote = QVBoxLayout(content)
        quote.setContentsMargins(3, 6, 3, 6)
        quote.setSpacing(15)
        marker_line = QHBoxLayout()
        pin = QLabel()
        pin.setPixmap(navigation_icon("location", "#15844a").pixmap(20, 20))
        marker_line.addWidget(pin)
        self.marker = _label("", 16, muted=True)
        marker_line.addWidget(self.marker, 1)
        quote.addLayout(marker_line)
        self.before = self._text(quote)
        focus = QFrame()
        focus.setObjectName("CurrentSentence")
        highlight = QVBoxLayout(focus)
        highlight.setContentsMargins(17, 10, 12, 10)
        self.current = self._text(highlight)
        self.translation = _label("", 17, muted=True)
        self.translation.setWordWrap(True)
        highlight.addWidget(self.translation)
        quote.addWidget(focus)
        self.after = self._text(quote)
        quote.addStretch(1)
        self.context.setWidget(content)
        body.addWidget(self.context, 5)
        footer = QHBoxLayout()
        self.restart = QPushButton(navigation_icon("refresh"), " 从头开始")
        self.restart.setObjectName("CourseLink")
        self.restart.setStyleSheet("font-size:17px;")
        self.restart.clicked.connect(lambda: self._launch(True))
        footer.addWidget(self.restart)
        footer.addStretch()
        self.resume = QPushButton()
        self.resume.setProperty("variant", "primary")
        self.resume.setStyleSheet("font-size:21px;font-weight:700;")
        self.resume.setFixedSize(230, 52)
        self.resume.clicked.connect(lambda: self._launch(False))
        footer.addWidget(self.resume)
        body.addLayout(footer)
        self.search.textChanged.connect(self.refresh)
        self.filters.value_changed.connect(self.refresh)
        self.rows.currentItemChanged.connect(self._select)
        self.modes.value_changed.connect(self._display)

    @staticmethod
    def _text(layout):
        from english_typing_trainer.ui.dictionary_views import LookupLabel
        label = LookupLabel()
        label.setObjectName("SentenceExcerpt")
        label.setTextFormat(Qt.PlainText)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        label.setWordWrap(True)
        label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(label)
        return label

    def refresh(self, *, key=None, mode=None):
        query = self.search.text().strip().casefold()
        category = self.filters.value()
        entries = [e for e in self.entries.values() if query in e.article.title.casefold() and (
            category == "all" or (category == "english" and e.reading) or (category == "chinese" and e.typing.mode=="chinese")
        )]
        entries.sort(key=lambda e: (e.progress().stamp or datetime.min, e.article.id), reverse=True)
        self.count.setText(str(len(entries)))
        self.rows.setVisible(bool(entries))
        self.empty.setVisible(not entries)
        self.right.setEnabled(bool(entries))
        target = key or (self.entry.article.id if self.entry else None)
        selected = 0
        with QSignalBlocker(self.rows):
            self.rows.clear()
            for i, entry in enumerate(entries):
                row = QFrame()
                row.setObjectName("ShelfRow")
                row.setAttribute(Qt.WA_TransparentForMouseEvents)
                row.setAccessibleName(entry.article.title)
                h = QHBoxLayout(row)
                h.setContentsMargins(12, 6, 6, 6)
                h.setSpacing(13)
                icon = QLabel()
                icon.setPixmap(thumbnail(entry.article))
                h.addWidget(icon)
                text = QVBoxLayout()
                text.setSpacing(3)
                name = ArticleTitle(entry.article.title)
                name.setFocusPolicy(Qt.NoFocus)
                text.addWidget(name)
                text.addWidget(_label(_description(entry.progress()), 14, muted=True))
                h.addLayout(text, 1)
                _add_row(self.rows, row, entry.article.id, 86)
                if entry.article.id == target:
                    selected = i
            if not entries:
                self.right.setCurrentIndex(2)
                self.entry = None
                return
            self.rows.setCurrentRow(selected)
        self.rows.scrollToItem(self.rows.currentItem())
        entry = entries[selected]
        self._set_entry(entry, mode if entry.article.id == target else None)

    def _select(self, item):
        if item:
            self._set_entry(self.entries[item.data(Qt.UserRole)])

    def _set_entry(self, entry: Entry, mode=None):
        self.entry = entry
        self.selected.emit(entry.article.id)
        self.cover.article = entry.article
        self.cover.setToolTip(entry.article.title)
        self.modes.setVisible(bool(entry.reading))
        self.chinese.setVisible(not entry.reading)
        self.modes.button("typing").setText(MODES[entry.typing.mode][0])
        self._display(mode or entry.latest)

    def _display(self, mode):
        self.right.setCurrentIndex(0)
        p = self.entry.progress(mode)
        self.mode = p.mode
        self.modes.set_value("reading" if self.mode == "reading" else "typing")
        self.practice.setVisible(self.mode == "typing")
        excerpt = self.service.excerpt(self.entry, self.mode)
        self.cover.meta = f"中文  ·  {excerpt.count:,} 字" if self.mode == "chinese" else f"英文  ·  {excerpt.count:,} 句"
        self.cover.update()
        prefix = "已读" if self.mode == "reading" else "已输入"
        self.position.setText("已完成" if p.done else prefix + " " + _numbers(p, excerpt.count))
        self.bar.setRange(0, max(1, p.total or excerpt.count))
        self.bar.setValue(p.position)
        marker = "上次读到" if self.mode == "reading" else "上次练到"
        self.marker.setText("已完成" if p.done else marker if p.stamp or p.position else "文章开头")
        for label, text in ((self.before, excerpt.previous), (self.current, excerpt.current),
                            (self.after, excerpt.following), (self.translation, excerpt.translation)):
            label.setText(text)
            label.setVisible(bool(text))
        self.context.verticalScrollBar().setValue(0)
        self.context.ensureWidgetVisible(self.current, 0, 8)
        self.restart.setVisible(not p.done and bool(p.position or p.stamp))
        self.resume.setText(_action(p) + "  →")

    def _launch(self, restart):
        p = self.entry.progress(self.mode)
        self.launch.emit(self.entry.article.id, p.mode, restart or p.done)


class LearningContentPage(QWidget):
    """One catalog and one shelf, with the same launch and management actions."""
    def __init__(self, context, reading, reader, preview, practice_control):
        super().__init__()
        self.service = ArticleShelf(context, reading)
        self.catalog = ArticleList()
        self.shelf = Bookshelf(self.service, preview, practice_control)
        self.reader = reader
        self.content_stack = QStackedWidget()
        for page in (self.catalog, self.shelf, reader):
            self.content_stack.addWidget(page)
        self.catalog.open_detail.connect(self.show_detail)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.content_stack)
        self.origin = self.catalog

    def current_section(self):
        if self.content_stack.currentWidget() is self.reader:
            return "reading"
        scope = self.catalog.filters.value()
        return "articles" if scope == "all" else scope

    def reload(self, articles):
        entries = self.service.entries(articles)
        self.catalog.entries = self.shelf.entries = entries
        self.catalog.refresh()
        if self.content_stack.currentWidget() is self.shelf:
            if entries:
                self.shelf.refresh(mode=self.shelf.mode)
            else:
                self.show_list()

    def show_list(self, scope=None):
        if scope is not None:
            self.catalog.filters.set_value(scope)
            with QSignalBlocker(self.catalog.search):
                self.catalog.search.clear()
        self.content_stack.setCurrentWidget(self.catalog)

    def show_detail(self, key, mode):
        with QSignalBlocker(self.shelf.search):
            self.shelf.search.clear()
        self.shelf.filters.set_value("all")
        self.content_stack.setCurrentWidget(self.shelf)
        self.shelf.refresh(key=key, mode=mode)
