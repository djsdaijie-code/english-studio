"""Compact review for a passage started directly from the lesson or its result."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from english_typing_trainer.services.study_notebook import Topic
from english_typing_trainer.ui.lesson_notes import NotePanel
from english_typing_trainer.ui.review_widgets import smooth_font
from english_typing_trainer.ui.speech_controls import SpeechControls
from english_typing_trainer.ui.word_review import WordReview


def course_translation(context, source, passage):
    """Only combine translations if the whole passage matches course material."""
    remaining = " ".join(passage.split())
    translations = {}
    for item in context.course_capability_service.lesson_items(*source):
        line = context.course_repository.get_sentence_by_stable_key(item.ref.item_stable_key)
        if line and line.chinese and line.english.strip():
            translations[" ".join(line.english.split())] = line.chinese
    keys = sorted(translations, key=len, reverse=True)
    parts = []
    while remaining:
        match = next((key for key in keys if remaining == key or remaining.startswith(key + " ")), None)
        if not match:
            return ""
        parts.append(translations[match])
        remaining = remaining[len(match):].lstrip()
    return "".join(parts)


class ParagraphReview(QWidget):
    def __init__(self, context, source, text, speed, request):
        super().__init__()
        self.setFont(smooth_font(self.font()))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        title = QLabel("整段回顾")
        title.setProperty("role", "section-title")
        row.addWidget(title)
        row.addStretch()
        self.controls = SpeechControls()
        self.controls.set_speed(speed)
        self.controls.play_button.setToolTip("朗读整段")
        self.controls.play_requested.connect(lambda rate: request(text, rate, self.controls, None))
        row.addWidget(self.controls)
        layout.addLayout(row)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setMinimumHeight(110)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        flow = QVBoxLayout(body)
        self.review = WordReview()
        self.review.display(text, context.database, paragraph=True)
        self.review.pronounce.connect(
            lambda word: request(word, float(self.controls.speed_combo.currentData()), self.controls, None)
        )
        flow.addWidget(self.review)
        translation = course_translation(context, source, text)
        if translation:
            toggle = QPushButton("展开整段译文")
            toggle.setCheckable(True)
            toggle.setAutoDefault(False)
            translated = QLabel(translation)
            translated.setTextFormat(Qt.PlainText)
            translated.setWordWrap(True)
            translated.hide()
            toggle.toggled.connect(translated.setVisible)
            toggle.toggled.connect(lambda on: toggle.setText("收起整段译文" if on else "展开整段译文"))
            flow.addWidget(toggle, alignment=Qt.AlignLeft)
            flow.addWidget(translated)
        course = context.course_repository.get_course(source[0])
        lesson = context.course_repository.get_lesson(*source)
        if course and lesson:
            self.notes = NotePanel()
            self.notes.bind(context, None)
            self.notes.show_summary(Topic("course:" + course.stable_key, course.title,
                                          lesson.stable_key, lesson.title))
            flow.addWidget(self.notes)
        flow.addStretch()
        scroll.setWidget(body)
        layout.addWidget(scroll)
