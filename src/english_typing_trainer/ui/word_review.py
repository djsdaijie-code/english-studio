"""Responsive interlinear annotations for a completed line or a whole passage."""
from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QPainter
from PySide6.QtWidgets import QSizePolicy, QToolButton, QWidget, QMenu

from english_typing_trainer.services.study_words import StudyWord, study_words, saved_terms
from english_typing_trainer.services.lexicon import lemma, local_phrases
from english_typing_trainer.ui.review_widgets import smooth_font
from english_typing_trainer.ui.theme import resource_root


class WordReview(QWidget):
    pronounce = Signal(str)
    collect = Signal(str, int, int)

    def __init__(self):
        super().__init__()
        self.words = []
        self.paragraph = False
        self.buttons = {}
        self.boxes = []
        self._speaker = QIcon(str(resource_root() / "icons" / "speaker.svg"))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.NoFocus)

    def display(self, text, database, *, paragraph=False, core=(), expressions=(), translation="", size=22, book=""):
        self.source = text
        self.database = database
        self.options = dict(paragraph=paragraph,core=core,expressions=expressions,translation=translation,size=size,book=book)
        for pair in self.buttons.values():
            for button in pair:
                button.hide()
                button.deleteLater()
        self.buttons.clear()
        self.paragraph = paragraph
        self.words = study_words(text, database, paragraph=paragraph, core=core, expressions=expressions,
                                 translation=translation, book=book)
        self.groups = self._group_words(translation, expressions, book)
        self.group_boxes = []
        self.setAccessibleName(text)
        self.font_en = smooth_font(self.font())
        self.font_en.setPixelSize(size)
        self.font_zh = smooth_font(self.font())
        self.font_zh.setPixelSize(max(13, round(size * 0.64)))
        self.en = QFontMetrics(self.font_en)
        self.zh = QFontMetrics(self.font_zh)
        if not paragraph:
            for i, word in enumerate(self.words):
                if not word.text:
                    continue
                play = self._button("朗读 " + word.text)
                play.setIcon(self._speaker)
                play.setProperty('wordIndex', i)
                play.clicked.connect(self._play_clicked)
                save = self._button("加入学习本 · " + word.text)
                save.setProperty('wordIndex', i)
                save.clicked.connect(self._save_clicked)
                self.buttons[i] = (play, save)
            self._stars()
        self._place(self.width())
        self.updateGeometry()
        self.update()

    def _group_words(self, translation, expressions, book):
        candidates = {k.lower(): v for k,v in local_phrases(self.source, translation)}
        # These are complete examples in notes. Keep the verb independently
        # visible for spelling and inflection practice.
        for term in ("the app freezes", "should save"):
            candidates.pop(term, None)
        if self.source.lower().startswith("the app ") and not self.paragraph:
            candidates["the app"] = "这个应用"
        for h in expressions:
            term = " ".join(h.get("expression","").casefold().split())
            if 2 <= len(term.split()) <= 8 and len(h.get("meaning","")) <= 12:
                candidates[term] = h["meaning"]
        if self.database:
            for (phrase,) in self.database.connect().execute(
                    "SELECT normalized_word FROM vocabulary_entries WHERE normalized_word LIKE '% %'"):
                if phrase in self.source.lower():
                    candidates.setdefault(phrase, "")
        saved = saved_terms(self.database, candidates, book)
        groups = []
        i = 0
        while i < len(self.words):
            first = self.words[i]
            for length in range(min(8,len(self.words)-i),1,-1):
                last = self.words[i+length-1]
                phrase = self.source[first.start:last.end]
                key = phrase.casefold().replace("’", "'")
                if key not in candidates:
                    continue
                status, meaning, here = saved.get(key, ("", "", False))
                active = key in saved and status != "mastered"
                if self.paragraph and not active:
                    continue
                gloss = candidates[key] or meaning
                if not gloss and not active:
                    continue
                highlight = active or (status != "mastered" and key != "the app")
                group = StudyWord(phrase,first.start,last.end,phrase,gloss,key in saved,highlight,status=="mastered",here)
                groups.append((i,i+length,group))
                i += length
                break
            else:
                groups.append((i,i+1,first))
                i += 1
        return groups

    def refresh_saved(self):
        if hasattr(self,"options"):
            self.display(self.source,self.database,**self.options)

    def meaning_for(self, text):
        return next((w.meaning for _,_,w in self.groups if lemma(text)==lemma(w.text) and w.meaning),
                    next((w.meaning for w in self.words if lemma(w.text)==lemma(text)), ""))

    def is_saved(self, text):
        return any(w.saved and lemma(w.text)==lemma(text) for w in self.words + [w for _,_,w in self.groups])

    def _play_clicked(self):
        self._sound(self.words[self.sender().property("wordIndex")].text)

    def _save_clicked(self):
        self._save(self.words[self.sender().property("wordIndex")])

    def _sound(self, text):
        self.pronounce.emit(text)

    def _save(self, word):
        if not word.here or word.mastered:
            self.collect.emit(word.text, word.start, word.end)

    def mark_saved(self, text):
        for word in self.words + [group for _,_,group in self.groups]:
            if lemma(word.text) == lemma(text):
                word.saved = word.here = True
                word.mastered = False
                word.highlight = True
        self.update()
        self._stars()

    def _stars(self):
        for i, (_, star) in self.buttons.items():
            word = self.words[i]
            saved = word.here and not word.mastered
            star.setText("★" if saved else "☆")
            star.setStyleSheet(self._style("#b97406" if saved else "#728c69"))
            tip = ("已掌握，点击重新加入复习" if word.mastered else "已加入学习本" if saved else
                   "也加入本课单词本" if word.saved else "加入学习本")
            star.setToolTip(tip)
            star.setAccessibleName(tip + " · " + word.text)

    @staticmethod
    def _style(color):
        return ("QToolButton { border:0; padding:0; margin:0; background:transparent;"
                "font:18px 'Segoe UI Symbol';color:" + color + "; }"
                "QToolButton:hover { background:rgba(80,200,120,0.17);border-radius:5px; }")

    def _button(self, tip):
        button = QToolButton(self)
        button.setFixedSize(26, 26)
        button.setFocusPolicy(Qt.NoFocus)
        button.setCursor(Qt.PointingHandCursor)
        button.setAccessibleName(tip)
        button.setToolTip(tip)
        button.setStyleSheet(self._style("#728c69"))
        button.show()
        return button

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.words:
            self._place(event.size().width())

    def sizeHint(self):
        return QSize(300, self.minimumHeight())

    def _place(self, width):
        margin = 5
        usable = max(64, width - 2*margin)
        gap = max(3, self.en.horizontalAdvance(" ") - 2) if self.paragraph else 11
        controls = 0 if self.paragraph else 27
        x = y = margin
        row_height = 0
        self.boxes = []
        self.group_boxes = []
        for start, end, group in self.groups:
            words = self.words[start:end]
            sizes = [max(self.en.horizontalAdvance(w.label)+3, 54 if not self.paragraph else 0) for w in words]
            inner = gap
            form = "" if self.paragraph else " · ".join(dict.fromkeys(
                lemma(w.text) for w in words if w.text and lemma(w.text) != w.text.lower()))
            form = "原形 " + form if form else ""
            if form:
                sizes[-1] = max(sizes[-1],self.zh.horizontalAdvance(form)+2)
            total = sum(sizes) + inner * (len(sizes)-1)
            w = min(usable,max(total,self.zh.horizontalAdvance(group.meaning)+4))
            if x > margin and x+w > usable+margin:
                y += row_height + 7
                x = margin
                row_height = 0
            line_y = y
            left = x + max(0,(w-total)//2)
            bottom = y
            for j, size in enumerate(sizes):
                size = min(size,w)
                if j and left + size > x+w:
                    line_y = bottom + 5
                    left = x
                i = start+j
                height = self.en.height()
                if self.en.horizontalAdvance(words[j].label)+2 > size:
                    height = self.en.boundingRect(QRect(0,0,size,10000),Qt.TextWrapAnywhere,words[j].label).height()
                box = QRect(left,line_y+controls,size,height)
                self.boxes.append(box)
                if i in self.buttons:
                    for k,btn in enumerate(self.buttons[i]):
                        btn.move(box.center().x()+(k-1)*26+1,line_y)
                bottom = max(bottom,box.bottom()+1)
                left += size + inner
            label_height = self.zh.height()+7 if group.meaning else 0
            rect = QRect(x,bottom,w,label_height)
            self.group_boxes.append((group,rect,form))
            row_height = max(row_height,bottom-y+label_height+(self.zh.height()+1 if form else 0)+2)
            x += w + gap
        desired = y + row_height + 3
        if self.minimumHeight() != desired:
            self.setFixedHeight(desired)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.TextAntialiasing)
        dark = self.palette().window().color().lightness() < 128
        ink = QColor("#e6f2ec" if dark else "#192f27")
        red = QColor("#ff8585" if dark else "#cb3238")
        muted = QColor("#99edc3" if dark else "#426550")
        for (start,end,group), (_,rect,form) in zip(getattr(self,"groups",[]),getattr(self,"group_boxes",[])):
            painter.setFont(self.font_en)
            painter.setPen(red if group.highlight else ink)
            for word, box in zip(self.words[start:end], self.boxes[start:end]):
                wrap = Qt.TextWrapAnywhere if box.height()>self.en.height() else Qt.TextSingleLine
                painter.drawText(box,Qt.AlignCenter | wrap,word.label)
            painter.setFont(self.font_zh)
            painter.setPen(red if group.highlight else muted)
            if group.highlight or end-start>1:
                x1, x2, y = rect.left()+2, rect.right()-2, rect.top()+3
                painter.drawLine(x1,y,x2,y)
                if end-start>1:
                    painter.drawLine(x1,y-4,x1,y)
                    painter.drawLine(x2,y-4,x2,y)
            if group.meaning:
                painter.drawText(rect.adjusted(0,5,0,0),Qt.AlignCenter,group.meaning)
            if form:
                painter.setPen(muted)
                area = QRect(rect.left(),rect.bottom()+1,rect.width(),self.zh.height()+1)
                painter.drawText(area,Qt.AlignCenter,form)
        painter.end()

    def _hit(self, point):
        for (start,end,group), (_,rect,_) in zip(getattr(self,"groups",[]),getattr(self,"group_boxes",[])):
            if self.paragraph and group.highlight:
                if rect.contains(point) or any(b.contains(point) for b in self.boxes[start:end]):
                    return group
            elif not self.paragraph and end-start>1 and rect.contains(point):
                return group
        return None

    def mouseMoveEvent(self, event):
        word = self._hit(event.position().toPoint())
        self.setCursor(Qt.PointingHandCursor if word else Qt.ArrowCursor)
        self.setToolTip((("点击朗读 " if self.paragraph else "朗读或收藏词组 ") + word.text) if word else "")
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            group = self._hit(event.position().toPoint())
            if group:
                if self.paragraph:
                    self.pronounce.emit(group.text)
                else:
                    menu = QMenu(self)
                    menu.addAction("朗读词组　" + group.text, lambda: self._sound(group.text))
                    tip = "重新加入复习" if group.mastered else "已收藏词组" if group.here else "收藏词组"
                    save = menu.addAction(tip + "　" + group.text, lambda: self._save(group))
                    save.setEnabled(group.mastered or not group.here)
                    menu.aboutToHide.connect(menu.deleteLater)
                    menu.popup(event.globalPosition().toPoint())
                event.accept()
                return
        super().mousePressEvent(event)
