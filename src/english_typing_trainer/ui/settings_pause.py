"""Suspend only the clocks belonging to the currently displayed exercise."""
from time import monotonic

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QLineEdit, QPlainTextEdit, QTextEdit
from shiboken6 import isValid


class SettingsPause:
    def __init__(self, window):
        self.window = window
        self.page = window.stack.currentWidget()
        self.focus = window.focusWidget()
        self.started = monotonic()
        self.session = None
        self.timers = []
        self.invalidated = False
        if isinstance(self.focus, (QPlainTextEdit, QTextEdit)):
            cursor = self.focus.textCursor()
            self.position = cursor.position()
            self.anchor = cursor.anchor()
            self.scroll = self.focus.verticalScrollBar().value()
        elif isinstance(self.focus, QLineEdit):
            self.position = self.focus.cursorPosition()
            self.anchor = self.focus.selectionStart()
            if self.anchor == self.position:
                self.anchor = self.focus.selectionEnd()

    def start(self):
        window, page = self.window, self.page
        self.age, update = window.context.learning_time_tracker.hold_for_dialog()
        window._handle_learning_update(update)
        if page in (window.practice_view, window.sentence_practice_view) and not page._lookup_active:
            self.session = page.learning if page is window.sentence_practice_view else page.session
            if self.session:
                self.typing_age = self.session.hold_for_dialog()
                self.timer_running = page._timer.isActive()
                page._timer.stop()
                page.begin_lookup()
        elif page is window.word_learning_page:
            for timer in (page.advance_timer, page.reset_timer):
                if timer.isActive():
                    self.timers.append((timer, timer.remainingTime(), timer.interval()))
                    timer.stop()

    def finish(self):
        window, page = self.window, self.page
        if self.invalidated or page is not window.stack.currentWidget():
            return
        if self.session:
            current = page.learning if page is window.sentence_practice_view else page.session
            if self.session is not current:
                return
            current.resume_after_dialog(self.typing_age)
            if page is window.sentence_practice_view:
                page._update_stats()
            if self.timer_running:
                page._timer.start()
            page.end_lookup()
        elif page is window.word_learning_page:
            elapsed = monotonic() - self.started
            if page.started is not None:
                page.started += elapsed
            if page.queue_started:
                page.queue_started += elapsed
            for timer, remaining, interval in self.timers:
                timer.timeout.connect(lambda t=timer, i=interval: t.setInterval(i), Qt.SingleShotConnection)
                timer.start(max(0, remaining))
        window.context.learning_time_tracker.resume_after_dialog(self.age)
        self.restore_focus()

    def restore_focus(self):
        field = self.focus
        if not field or not isValid(field) or not field.isVisible() or not field.isEnabled():
            return
        field.setFocus(Qt.OtherFocusReason)
        if isinstance(field, (QPlainTextEdit, QTextEdit)):
            end = field.document().characterCount() - 1
            cursor = field.textCursor()
            cursor.setPosition(min(self.anchor, end))
            cursor.setPosition(min(self.position, end), QTextCursor.KeepAnchor)
            field.setTextCursor(cursor)
            field.verticalScrollBar().setValue(self.scroll)
        elif isinstance(field, QLineEdit):
            if self.anchor >= 0:
                field.setSelection(self.anchor, self.position - self.anchor)
            else:
                field.setCursorPosition(self.position)
