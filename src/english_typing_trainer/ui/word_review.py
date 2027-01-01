"""Responsive interlinear annotations for a completed line or a whole passage."""
from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QPainter
from PySide6.QtWidgets import QSizePolicy, QToolButton, QWidget, QMenu

from english_typing_trainer.services.study_words import StudyWord, inline_meaning, study_words, saved_terms
from english_typing_trainer.services.lexicon import lemma, local_phrases
from english_typing_trainer.ui.review_widgets import smooth_font
from english_typing_trainer.ui.theme import resource_root


class WordReview(QWidget):
    pronounce = Signal(str)
    collect = Signal(str, int, int)
    gloss_requested = Signal(object, bool)
    lookup_requested = Signal(str, object, int)

    def __init__(self):
        super().__init__()
        self.words = []
        self.paragraph = False
        self.buttons = {}
        self.gloss_status = {}
        self.sense_for = {}
        self.boxes = []
        self.word_gloss_boxes = {}
        self._speaker = QIcon(str(resource_root() / "icons" / "speaker.svg"))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.NoFocus)

    def display(self, text, database, *, paragraph=False, core=(), expressions=(), translation="", size=22, book="", source_key=""):
        if (getattr(self, "source", None) != text or self.options["book"] != book
                or self.options["source_key"] != source_key or self.paragraph != paragraph):
            self.gloss_status.clear()
        self.lookup_index = -1
        self.source = text
        self.database = database
        self.options = dict(paragraph=paragraph,core=core,expressions=expressions,translation=translation,size=size,book=book,source_key=source_key)
        for pair in self.buttons.values():
            for button in pair:
                button.hide()
                button.deleteLater()
        self.buttons.clear()
        self.paragraph = paragraph
        self.words = study_words(text, database, paragraph=paragraph, core=core, expressions=expressions,
                                 translation=translation, book=book, source_key=source_key, sense_for=self.sense_for)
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
                save = self._button("加入生词本 · " + word.text)
                save.setProperty('wordIndex', i)
                save.clicked.connect(self._save_clicked)
                self.buttons[i] = (play, save)
            self._stars()
        self._place(self.width())
        self.updateGeometry()
        self.update()
        if not paragraph:
            for word in self.words:
                if word.here and not word.mastered and not word.meaning and not self.gloss_status.get(lemma(word.text)):
                    self.gloss_requested.emit(word, False)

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
        # Only add a local grouping when this translation supports it and no
        # supplied or previously saved phrase competes for those words.
        extra = set()
        if not self.paragraph:
            for term, gloss in (("likely cause", "可能的原因"), ("in simple english", "用简单的英语")):
                if term not in self.source.casefold() or gloss not in translation:
                    continue
                if term in candidates and not candidates[term]:
                    candidates[term] = gloss
                elif not any(set(term.split()) & set(t.split()) for t in candidates):
                    candidates[term] = gloss
                    extra.add(term)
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
                status, meaning, here, _ = saved.get(key, ("", "", False, None))
                active = key in saved and status != "mastered"
                if self.paragraph and not active:
                    continue
                gloss = candidates[key] or meaning
                if not gloss and not active:
                    continue
                highlight = active or (status != "mastered" and key not in ("the app", "default settings") and key not in extra)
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
        if not self.paragraph and " " not in text:
            exact = next((w for w in self.words if w.text.casefold() == text.casefold()), None)
            if exact:
                return (inline_meaning(exact.text, self.source, self.options["translation"],
                                       self.options["expressions"], exact.meaning if exact.here else "")
                        or exact.meaning)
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

    def mark_saved(self, text, context_id=None):
        for word in self.words + [group for start, end, group in self.groups if end-start > 1]:
            if lemma(word.text) == lemma(text):
                if not self.paragraph and " " not in word.text:
                    word.meaning = self.meaning_for(word.text)
                    word.context_id = context_id or word.context_id
                word.saved = word.here = True
                sense = self.sense_for.get(context_id)
                word.mastered = bool(sense and sense.mastered)
                word.highlight = True
        self._place(self.width())
        self.updateGeometry()
        self.update()
        self._stars()

    def update_gloss(self, word, status="", meaning=""):
        key = lemma(word.text)
        self.gloss_status[key] = status
        for token in self.words:
            if lemma(token.text) == key and token.here and not token.mastered:
                token.context_id = word.context_id
                if meaning:
                    token.meaning = meaning
        self._place(self.width())
        self._stars()
        self.updateGeometry()
        self.update()

    def _gloss_tip(self, word):
        status = self.gloss_status.get(lemma(word.text))
        if status == "查询中…":
            return "正在按本句查询，可直接进入下一句"
        if status == "未配置":
            return "请在设置中配置 DeepSeek 密钥后右键重试"
        if status == "右键重试":
            return "这次没查到，右键可重新获取释义"
        if status == "手动释义":
            return "保留了手动填写的释义"
        return "右键重新获取释义"

    def _stars(self):
        for i, (_, star) in self.buttons.items():
            word = self.words[i]
            saved = word.here and not word.mastered
            star.setText("★" if saved else "☆")
            star.setStyleSheet(self._style("#b97406" if saved else "#728c69"))
            tip = ("已掌握，点击重新加入复习" if word.mastered else "已加入生词本" if saved else
                   "也加入本课单词本" if word.saved else "加入生词本")
            if saved:
                tip += " · " + self._gloss_tip(word)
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

    def _gloss_height(self, text, width):
        if not text:
            return 0
        if self.zh.horizontalAdvance(text) <= width - 4:
            return self.zh.height() + 7
        return self.zh.boundingRect(QRect(0, 0, max(1, width-4), 10000), Qt.TextWrapAnywhere, text).height() + 7

    def _place(self, width):
        margin = 5
        usable = max(64, width - 2*margin)
        gap = max(3, self.en.horizontalAdvance(" ") - 2) if self.paragraph else 11
        controls = 0 if self.paragraph else 27
        x = y = margin
        row_height = 0
        self.boxes = []
        self.group_boxes = []
        self.word_gloss_boxes = {}
        for start, end, group in self.groups:
            words = self.words[start:end]
            sizes = [max(self.en.horizontalAdvance(w.label)+3, 54 if not self.paragraph else 0) for w in words]
            # Reserve each starred word's own width, even inside a larger phrase.
            glosses = []
            for j, word in enumerate(words):
                active = not self.paragraph and not word.mastered and (
                    word.here or (word.saved and word.meaning))
                gloss = ""
                if active:
                    status = self.gloss_status.get(lemma(word.text))
                    gloss = "查询中…" if status == "查询中…" else word.meaning or status or "右键查义"
                glosses.append(gloss)
                if gloss:
                    sizes[j] = max(sizes[j], self.zh.horizontalAdvance(gloss)+6)
            group_gloss = "" if len(words) == 1 and glosses[0] else group.meaning
            inner = gap
            form = "" if self.paragraph else " · ".join(dict.fromkeys(
                lemma(w.text) for w in words if w.text and lemma(w.text) != w.text.lower()))
            form = "原形 " + form if form else ""
            if form:
                sizes[-1] = max(sizes[-1],self.zh.horizontalAdvance(form)+2)
            total = sum(sizes) + inner * (len(sizes)-1)
            w = min(usable,max(total,self.zh.horizontalAdvance(group_gloss)+4))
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
                word_bottom = box.bottom()+1
                if glosses[j]:
                    label = QRect(left, word_bottom, size, self._gloss_height(glosses[j], size))
                    self.word_gloss_boxes[i] = (glosses[j], label)
                    word_bottom += label.height()
                bottom = max(bottom,word_bottom)
                left += size + inner
            label_height = self._gloss_height(group_gloss, w)
            if len(words) > 1 and any(glosses):
                bottom += 4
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
            for i in range(start, end):
                word, box = self.words[i], self.boxes[i]
                if i == self.lookup_index:
                    painter.fillRect(box, QColor("#175334" if dark else "#c2f5c9"))
                painter.setPen(red if group.highlight or i in self.word_gloss_boxes else ink)
                wrap = Qt.TextWrapAnywhere if box.height()>self.en.height() else Qt.TextSingleLine
                painter.drawText(box,Qt.AlignCenter | wrap,word.label)
            painter.setFont(self.font_zh)
            for i in range(start, end):
                if i in self.word_gloss_boxes:
                    gloss, label = self.word_gloss_boxes[i]
                    painter.setPen(red)
                    painter.drawLine(label.left()+2, label.top()+2, label.right()-2, label.top()+2)
                    painter.drawText(label.adjusted(2,5,-2,0), Qt.AlignCenter | Qt.TextWrapAnywhere, gloss)
            painter.setPen(red if group.highlight else muted)
            single_star = end-start == 1 and start in self.word_gloss_boxes
            if not single_star and (group.highlight or end-start>1):
                x1, x2, y = rect.left()+2, rect.right()-2, rect.top()+3
                painter.drawLine(x1,y,x2,y)
                if end-start>1:
                    painter.drawLine(x1,y-4,x1,y)
                    painter.drawLine(x2,y-4,x2,y)
            if group.meaning and not single_star:
                painter.drawText(rect.adjusted(2,5,-2,0),Qt.AlignCenter | Qt.TextWrapAnywhere,group.meaning)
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

    def _starred_at(self, point):
        for i, (_, rect) in self.word_gloss_boxes.items():
            if (rect.contains(point) or self.boxes[i].contains(point)
                    or self.buttons[i][1].geometry().contains(point)):
                return self.words[i]
        return None

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            for i, rect in enumerate(self.boxes):
                if rect.contains(event.position().toPoint()):
                    self.lookup_index = i
                    self.update()
                    self.lookup_requested.emit(self.words[i].text, self, self.words[i].start)
                    return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event):
        point = event.position().toPoint()
        word = self._hit(point)
        starred = self._starred_at(point)
        self.setCursor(Qt.PointingHandCursor if word else Qt.ArrowCursor)
        tip = (("点击朗读 " if self.paragraph else "朗读或收藏词组 ") + word.text) if word else ""
        self.setToolTip(self._gloss_tip(starred) if starred else tip)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            word = self._starred_at(event.position().toPoint())
            if word:
                menu = QMenu(self)
                action = menu.addAction("重新获取释义")
                action.setToolTip("仅将单词和本句发送给 DeepSeek，可能产生费用")
                menu.setToolTipsVisible(True)
                status = self.gloss_status.get(lemma(word.text))
                if status in ("查询中…", "手动释义"):
                    action.setText("正在查询…" if status == "查询中…" else "已保留手动释义")
                    action.setEnabled(False)
                action.triggered.connect(lambda: self.gloss_requested.emit(word, True))
                menu.aboutToHide.connect(menu.deleteLater)
                group_index = next(i for i, (_, _, group) in enumerate(self.groups)
                                   if group.start <= word.start < group.end)
                rect = self.group_boxes[group_index][1]
                point = self.mapToGlobal(rect.topRight())
                point.setX(point.x() + 6)
                point.setY(event.globalPosition().toPoint().y())
                menu.popup(point)
                event.accept()
                return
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
