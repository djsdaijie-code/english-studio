"""The two listening modes live inside the current sentence practice view."""
from __future__ import annotations

import re
import sqlite3
import wave

from PySide6.QtCore import QSize, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import (
    QApplication, QFrame, QLabel, QLineEdit, QMessageBox, QSizePolicy, QVBoxLayout,
)

from english_typing_trainer.services.saved_sentences import SavedSentenceService
from english_typing_trainer.services.shadowing import RecordingStore, Recordings, comparison
from english_typing_trainer.ui.practice_view import FocusTextBrowser
from english_typing_trainer.ui.shadow_audio import Microphone, ReferenceWave
from english_typing_trainer.ui.shadow_tracks import (
    COLORS, NAMES, Track, button, clock, group, icon, strip,
)
from english_typing_trainer.ui.theme import resolve_theme
from .speaking_feedback import SpeakingFeedback


class ListeningPanel(QFrame):
    mode_requested = Signal(str)
    return_focus = Signal()
    recording_changed = Signal(bool)
    advance = Signal()
    practice_again = Signal()
    request_audio = Signal(int, float, bool)
    speed_selected = Signal(float)
    stop_audio = Signal()
    play_recording = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Listening")
        self.setFocusPolicy(Qt.StrongFocus)
        self.mode = ""
        self.extra_dictation = False
        self.index = -1
        self.key = ""
        self.records = Recordings()
        self.store = self.favorites = self.playback = None
        self.recording = False
        self.mic = Microphone(self)
        self.mic.failed.connect(self.record_error)
        self.mic.level.connect(self.live_level)
        self.decoder = ReferenceWave(self)
        self.decoder.ready.connect(self.reference_ready)
        self.decoder.failed.connect(lambda: self.tracks["standard"].details.setText("无法读取波形"))
        self.order = "original"
        self.active = None
        self.pending = []
        self.generation = 0
        self.original = self.translation = ""
        self._build()
        self.theme("light")

    def bind(self, context, playback):
        self.feedback.context = context
        self.store = RecordingStore(context.paths.data_dir)
        self.favorites = SavedSentenceService(context.database)
        self.playback = playback
        playback.player.mediaStatusChanged.connect(self.media_changed)
        playback.player.positionChanged.connect(self.position_changed)

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(30, 20, 30, 18)
        emblem = QLabel()
        emblem.setPixmap(icon("headset").pixmap(28, 28))
        heading = QLabel("听说练习")
        heading.setObjectName("heading")
        self.dictate = button("听写", lambda: self.mode_requested.emit("dictate"))
        self.speak = button("跟读", lambda: self.mode_requested.emit("speak"))
        self.switch = group(self.dictate, self.speak)
        self.count = QLabel()
        self.count.setObjectName("count")
        self.hide_text = button("隐藏原文", self.toggle_text, symbol="eye")
        self.star = button("收藏整句", self.save_sentence, symbol="star")
        layout.addWidget(strip(emblem, heading, self.switch, None, self.count, self.hide_text, self.star, gap=12))
        self.source = FocusTextBrowser()
        self.source.setObjectName("model")
        self.source.setReadOnly(True)
        self.source.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.source.document().setDocumentMargin(0)
        self.source.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.source.document().documentLayout().documentSizeChanged.connect(
            lambda size: self.source.setFixedHeight(max(54, min(195, round(size.height()) + 6))))
        layout.addWidget(self.source)
        self.chinese = QLabel()
        self.chinese.setTextFormat(Qt.PlainText)
        self.chinese.setWordWrap(True)
        self.chinese.setObjectName("chinese")
        self.trans_row = strip(self.chinese, button("", self.copy, symbol="copy"), None)
        self.trans_row.layout().setStretch(0, 1)
        self.trans_row.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.trans_row.layout().itemAt(1).widget().setToolTip("复制译文")
        layout.addWidget(self.trans_row)
        self.tracks = {k: Track(self, k) for k in NAMES}
        for row in self.tracks.values():
            layout.addWidget(row, 1)
        self.replay = button("重听   Ctrl+R", lambda: self.play("standard"), "outline", "again")
        self.hint_button = button("提示下一个词", self.hint, "outline")
        self.prompt = QLabel()
        self.prompt.setTextFormat(Qt.PlainText)
        self.prompt.setObjectName("hint")
        self.prompt.setWordWrap(True)
        self.dict_row = strip(None, self.replay, self.hint_button, self.prompt, None, gap=16)
        layout.addWidget(self.dict_row)
        self.extra_input = QLineEdit()
        self.extra_input.setPlaceholderText("听写加练，不改变原跟打进度。按 Enter 核对")
        self.extra_input.returnPressed.connect(self.check_extra)
        layout.addWidget(self.extra_input)
        self.compare = button("对比播放", self.play_comparison, "primary", "compare")
        self.choices = {k:button(label, lambda _, key=k: self.choose(key))
                        for k, label in (("original","原音对比"), ("growth","听见成长"), ("full","完整对比"))}
        self.choices[self.order].setChecked(True)
        self.sequence = QLabel()
        self.sequence.setObjectName("sequence")
        self.sequence.setWordWrap(True)
        self.sequence.setMinimumWidth(110)
        self.compare_row = strip(self.compare, group(*self.choices.values()), self.sequence, gap=16)
        self.compare_row.layout().setStretch(2, 1)
        layout.addWidget(self.compare_row)
        self.feedback = SpeakingFeedback(self)
        layout.addWidget(self.feedback)
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(Qt.PlainText)
        self.notice.setObjectName("notice")
        layout.addWidget(self.notice)
        self.again = button("再练本句", self.practice_again.emit, "outline", "again")
        self.next = button("下一句    Enter", self.advance.emit, "primary")
        self.cancel_button = button("取消录音   Esc", self.cancel_record, "outline")
        timer = QLabel()
        timer.setPixmap(icon("clock", "#709380").pixmap(20, 20))
        self.footer = strip(timer, QLabel("打字计时已暂停"), None, self.cancel_button, self.again, self.next, gap=12)
        self.footer.setObjectName("footer")
        self.footer.layout().setContentsMargins(0, 12, 0, 0)
        layout.addWidget(self.footer)
        self.cancel_button.hide()

    def theme(self, name):
        dark = resolve_theme(name) == "dark"
        bg, fg, muted, edge, accent, tint = (
            ("#202d29","#f4faf6","#bbcbc5","#445850","#99edc3","#244f3c") if dark else
            ("#ffffff","#14211c","#586e62","#d5e8de","#086825","#dcf8d9"))
        self.setStyleSheet(f"""
        QFrame#Listening {{background:{bg}; border:1px solid {edge};border-radius:19px;}}
        #Listening QWidget {{background:transparent; color:{fg};border:none;font-size:16px;}}
        #Listening QLabel#heading {{font-size:23px;font-weight:700;}}
        #Listening QLabel#chinese {{font-size:24px;color:{muted};font-weight:600;}}
        #Listening QLabel#trackTitle {{font-size:20px;font-weight:650;}}
        #Listening QLabel#sub {{font-size:14px;color:{muted};}}
        #Listening QLabel#notice, #Listening QLabel#hint {{color:{accent};font-size:15px;}}
        #Listening QTextBrowser#model {{font-size:42px;font-weight:650;padding:0;}}
        #Listening QLineEdit {{font-size:23px;border:1px solid {accent};border-radius:13px;padding:12px;}}
        #Listening QFrame#track {{border-bottom:1px solid {edge};}}
        #Listening QWidget#speakingFeedback {{border-top:1px solid {edge};padding-top:6px;}}
        #Listening QFrame#scoreCard {{background:{"#1d392f" if dark else "#f0fbf5"};border:1px solid {"#426956" if dark else "#b9e6cd"};border-radius:17px;}}
        #Listening QFrame#scoreDivider {{background:{"#456f5e" if dark else "#b2e0c7"};}}
        #Listening QLabel#scoreCaption {{font-size:22px;font-weight:500;}}
        #Listening QLabel#scoreValue {{font-family:"Segoe UI";font-size:176px;font-weight:900;max-height:164px;color:{accent};}}
        #Listening QLabel#scoreValue[compact="true"] {{font-size:96px;max-height:102px;}}
        #Listening QLabel#scoreScale {{font-size:27px;font-weight:600;color:{muted};padding-bottom:10px;}}
        #Listening QLabel#scoreComparison {{font-size:18px;color:{muted};}}
        #Listening QLabel#scoreDelta, #Listening QLabel#scoreDrop {{font-size:18px;font-weight:650;
            color:{accent};background:{"#28583e" if dark else "#d0f1da"};border-radius:13px;padding:2px 12px;}}
        #Listening QLabel#scoreDrop {{background:{"#573a26" if dark else "#ffebd8"};color:{"#ffd09c" if dark else "#92410c"};}}
        #Listening QLabel#scoreLabel {{color:{accent};font-size:25px;font-weight:700;}}
        #Listening QLabel#scoreNote {{color:{fg};font-size:23px;}}
        #Listening QWidget#footer {{border-top:1px solid {edge};}}
        #Listening QWidget#pills {{border:1px solid {edge};border-radius:17px;}}
        #Listening QPushButton {{color:{fg}; padding:0 9px;min-height:34px; border-radius:16px;font-size:17px;}}
        #Listening QPushButton:disabled {{color:{muted};}}
        #Listening QPushButton:hover {{background:{tint};}}
        #Listening QPushButton:checked {{background:{tint};color:{accent};font-weight:600;}}
        #Listening #pills QPushButton {{padding:0 14px; min-width:62px;}}
        #Listening QPushButton#primary {{background:#086e26;color:white;font-weight:600;
             font-size:18px;min-height:40px;border-radius:12px;padding:0 20px;}}
        #Listening QPushButton#primary:hover {{background:#108539;}}
        #Listening QPushButton#locked {{color:{"#ffb95e" if dark else "#ae5900"};}}
        #Listening QPushButton#outline {{border:1px solid {edge};border-radius:16px;}}
        /* Child controls are transparent, but a dialog needs its own opaque surface. */
        #Listening QToolTip {{background:{bg};color:{fg};border:1px solid {edge};padding:4px 8px;font-size:15px;}}
        #Listening QMessageBox {{background:{bg};color:{fg};}}
        #Listening QMessageBox QLabel {{color:{fg};font-size:16px;padding:3px 0 8px;}}
        #Listening QMessageBox QLabel#qt_msgbox_label {{min-width:366px;font-size:20px;font-weight:600;}}
        #Listening QMessageBox QPushButton {{background:{bg};color:{fg};border:1px solid {edge};
            border-radius:9px;min-width:72px;min-height:36px;padding:0 14px;font-size:16px;}}
        #Listening QMessageBox QPushButton:focus {{border:1px solid {accent};}}
        #Listening QMessageBox QPushButton:hover {{background:{tint};}}
        #Listening QMessageBox QPushButton#recordConfirm {{background:#086e26;color:white;border:none;}}
        #Listening QMessageBox QPushButton#recordConfirm:hover, #Listening QMessageBox QPushButton#recordConfirm:focus {{background:#108539;}}
        #Listening QMessageBox QPushButton#recordDelete {{background:#b6362c;color:white;border:none;}}
        #Listening QMessageBox QPushButton#recordDelete:hover, #Listening QMessageBox QPushButton#recordDelete:focus {{background:#93261f;}}
        #Listening #footer QPushButton {{min-height:44px;padding:0 21px;border-radius:12px;}}
        """)
        self.tracks["standard"].action.theme(name)
        self.accent = accent
        if not self.recording:
            self.refresh_records()

    def open_sentence(self, index, key, sentence, translation, phrases, speed):
        self.interrupt()
        self.decoder.clear()
        self.feedback.kind = "latest"
        self.key, self.index = key, index
        self.original, self.translation = sentence, translation
        self.extra_input.clear()
        self.prompt.clear()
        self.hint_index = 0
        self.words = list(re.finditer(r"\S+", sentence))
        self.notice.clear()
        self.notice.hide()
        self.source.setPlainText(sentence)
        for phrase in phrases:
            if not phrase.strip():
                continue
            for found in re.finditer(r"(?<!\w)" + re.escape(phrase.strip()) + r"(?!\w)", sentence, re.I):
                cursor = QTextCursor(self.source.document())
                cursor.setPosition(len(sentence[:found.start()].encode("utf-16-le")) // 2)
                cursor.setPosition(len(sentence[:found.end()].encode("utf-16-le")) // 2, QTextCursor.KeepAnchor)
                fmt = QTextCharFormat()
                fmt.setUnderlineStyle(QTextCharFormat.SingleUnderline)
                fmt.setUnderlineColor(QColor("#18af4a"))
                cursor.mergeCharFormat(fmt)
        self.chinese.setText(translation)
        self.chinese.setMaximumWidth(self.chinese.fontMetrics().horizontalAdvance(translation) + 6)
        self.records = Recordings()
        try:
            if self.store and key:
                self.records = self.store.load(key)
        except (OSError, EOFError, ValueError, wave.Error):
            self.message("本句录音暂时无法打开，原文件已保留。")
        self.refresh_records()
        self.saved(False)
        if self.favorites:
            try:
                self.saved(any(row.generated_text == sentence for row in self.favorites.list_sentences()))
            except sqlite3.Error:
                self.message("暂时无法读取收藏。")
        standard = self.tracks["standard"]
        standard.details.setText("课程示范")
        standard.display()
        standard.action.set_speed(speed)
        self.request_audio.emit(index, self.speed, False)

    def show_mode(self, mode):
        self.mode = mode
        self.feedback.refresh()
        speaking = mode == "speak"
        self.speak.setChecked(speaking)
        self.dictate.setChecked(not speaking)
        for w in (self.tracks["first"], self.tracks["latest"], self.compare_row,
                  self.trans_row, self.footer, self.count, self.star):
            w.setVisible(speaking)
        self.dict_row.setVisible(not speaking)
        self.extra_input.setVisible(self.extra_dictation)
        self.trans_row.setVisible(speaking and bool(self.translation))
        self.set_text_visible(speaking)
        self.tracks["standard"].play.setIconSize(QSize(26,26) if speaking else QSize(36,36))
        self.setFocus(Qt.OtherFocusReason)

    def check_extra(self):
        if self.extra_input.text().strip() == self.original.strip():
            self.message("听写正确。可以切换到跟读，或返回跟打。")
        else:
            self.message("再核对一下原文。按 Ctrl+R 重听。")
        self.set_text_visible(True)

    def leave(self):
        self.interrupt()
        self.decoder.clear()
        self.feedback.hide()
        self.mode = ""
        self.extra_dictation = False
        self.index = -1

    def message(self, text=""):
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    def set_text_visible(self, visible):
        self.source.setVisible(visible)
        self.hide_text.setText("隐藏原文" if visible else "显示原文")
        if not visible:
            self.prompt.clear()

    def toggle_text(self):
        self.set_text_visible(self.source.isHidden())
        self.return_focus.emit()

    def copy(self):
        QApplication.clipboard().setText(self.translation)
        self.message("已复制译文。")

    def saved(self, yes):
        self.star.setIcon(icon("star", "#dd9100" if yes else "#388568", yes))
        self.star.setText("已收藏" if yes else "收藏整句")

    def save_sentence(self):
        if self.favorites:
            try:
                self.favorites.save(self.original, self.translation)
                self.saved(True)
            except (sqlite3.Error, ValueError):
                self.message("收藏失败，请稍后再试。")

    def refresh_records(self):
        self.feedback.refresh()
        self.count.setText(f'累计跟读 <b style="font-size:23px;color:{self.accent}">{self.records.count}</b> 次')
        self.tracks["first"].set_take(self.records.first, pending=self.records.first_deleted)
        self.tracks["latest"].set_take(self.records.latest, shared=self.records.shared)
        self.draw_order()

    def choose(self, mode):
        self.stop()
        self.order = mode
        self.choices[mode].setChecked(True)
        self.draw_order()
        self.message()

    def draw_order(self):
        order = {"original": ("standard","latest"), "growth": ("first","latest"),
                 "full": ("standard","first","latest")}[self.order]
        self.sequence.setText("　→　".join(
            f'<span style="color:{COLORS[k]}">●</span> {NAMES[k]}' for k in order))

    def hint(self):
        for i, match in enumerate(self.words):
            if i >= self.hint_index and match.end() > self.position():
                self.hint_index = i + 1
                self.prompt.setText(match.group())
                break
        else:
            self.prompt.setText("已到句末")
        self.return_focus.emit()

    @property
    def speed(self):
        return self.tracks["standard"].action.speed

    def speed_changed(self, speed):
        if self.recording or not self.mode:
            return
        self.stop()
        self.speed_selected.emit(speed)
        self.decoder.clear()
        self.tracks["standard"].display()
        self.tracks["standard"].details.setText("课程示范")
        self._start("standard")
        self.return_focus.emit()

    def reference_ready(self, seconds, samples):
        self.tracks["standard"].display(seconds, samples)
        self.tracks["standard"].details.setText("课程示范")

    def play(self, kind):
        if self.recording:
            return
        previous = self.active
        self.stop()
        if previous != kind:
            self._start(kind)
        self.return_focus.emit()

    def play_comparison(self):
        if self.recording:
            return
        if self.active:
            self.stop()
            return
        order = comparison(self.order, self.records)
        if not order:
            if not self.records.latest:
                self.message("先点「我来读」保存一次录音，就能和标准原音对比。")
            elif not self.records.first:
                self.message("下次保存的录音将成为首次录音。现在可以选择「原音对比」。")
            else:
                self.message("首次和最近是同一条录音。再录一次即可对比，也可以选择「原音对比」。")
            return
        self.pending = list(order[1:])
        self.compare.setText("停止播放")
        self._start(order[0])

    def _start(self, kind):
        self.message()
        self.active = kind
        row = self.tracks[kind]
        row.set_playing(True)
        if kind == "standard":
            self.request_audio.emit(self.index, self.speed, True)
        else:
            take = getattr(self.records, kind)
            if not take or not take.path.is_file():
                self.set_state("error", "本条录音不可用。")
                return
            self.play_recording.emit(take.path)

    def set_state(self, state, message=""):
        if not self.active:
            return
        if state == "error":
            self.stop()
            self.message(message or "播放失败，请检查音频设备。")
        elif state == "loading":
            self.message(message or "正在准备示范…")
        elif state == "playing":
            self.message()
            if self.active == "standard" and self.playback and self.playback.current_path:
                self.decoder.load(self.playback.current_path)

    def position_changed(self, position):
        if self.active and self.playback.player.duration() > 0:
            row = self.tracks[self.active]
            row.wave.progress = position / self.playback.player.duration()
            row.wave.update()
            if self.mode == "dictate":
                row.time.setText(clock(position / 1000) + " / " + clock(self.playback.player.duration() / 1000))

    def media_changed(self, status):
        if status != QMediaPlayer.EndOfMedia or not self.active:
            return
        self.tracks[self.active].set_playing(False)
        generation = self.generation
        self.active = None
        if self.pending:
            def following():
                if generation == self.generation and self.pending and self.mode:
                    self._start(self.pending.pop(0))
            QTimer.singleShot(0, self, following)
        else:
            self.compare.setText("对比播放")

    def stop(self):
        self.generation += 1
        self.pending = []
        if self.active:
            self.tracks[self.active].set_playing(False)
        self.active = None
        self.compare.setText("对比播放")
        self.stop_audio.emit()

    def interrupt(self):
        if self.recording:
            self.cancel_record()
        self.stop()

    def _record_controls(self, running):
        self.feedback.setEnabled(not running)
        self.recording = running
        self.recording_changed.emit(running)
        for item in (self.switch, self.tracks["first"], self.tracks["standard"], self.compare_row,
                     self.again, self.next, self.tracks["latest"].play):
            item.setEnabled(not running)
        self.cancel_button.setVisible(running)
        if running:
            action = self.tracks["latest"].action
            action.setIcon(icon("stop", "#c43931", True))
            action.setText("停止录音")
            action.setToolTip("按 R 或空格停止并保存，按 Esc 取消")
            self.tracks["latest"].details.setText("录音中")
            self.tracks["latest"].display()
        else:
            self.refresh_records()

    def live_level(self, seconds, samples):
        if self.recording:
            self.tracks["latest"].display(seconds, samples)

    def toggle_record(self):
        if self.mode != "speak" or not self.store or not self.key:
            self.message("当前句缺少稳定标识，无法保存录音。")
            return
        self.setFocus()
        if self.recording:
            try:
                pcm, rate = self.mic.finish()
                self.records = self.store.save(self.key, pcm, rate)
            except (OSError, ValueError, RuntimeError, wave.Error, EOFError) as exc:
                self.record_error(str(exc) if isinstance(exc, ValueError) else "保存失败，请检查麦克风和磁盘空间。原录音已保留。")
                return
            self._record_controls(False)
            if self.records.shared and self.records.count > 1:
                self.message("本次录音已保存并锁定为新的首次录音。")
            else:
                self.message("本次录音已保存在本机。")
            self.feedback.after_save()
            return
        self.stop()
        try:
            self.mic.start()
        except (RuntimeError, OSError) as exc:
            self.mic.cancel()
            self.message(str(exc))
            return
        self._record_controls(True)
        self.message("正在录音　·　两分钟内按 R 或空格停止并保存　·　Esc 取消")

    def record_error(self, message):
        self._record_controls(False)
        self.message(message)

    def cancel_record(self):
        if self.recording:
            self.mic.cancel()
            self._record_controls(False)
            self.message("已取消，原录音已保留。")

    def confirm_recording(self, title, question, details, action, *, destructive=False):
        box = QMessageBox(self)
        box.setOption(QMessageBox.Option.DontUseNativeDialog)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.PlainText)
        box.setText(question)
        box.setInformativeText(details)
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        confirm = box.button(QMessageBox.Yes)
        confirm.setText(action)
        confirm.setObjectName("recordDelete" if destructive else "recordConfirm")
        confirm.style().unpolish(confirm)
        confirm.style().polish(confirm)
        box.button(QMessageBox.Cancel).setText("取消")
        box.setDefaultButton(QMessageBox.Cancel)
        box.setEscapeButton(QMessageBox.Cancel)
        try:
            return box.exec() == QMessageBox.Yes
        finally:
            box.deleteLater()

    def delete_first(self):
        first = self.records.first
        if not first or self.recording:
            return
        self.stop()
        info = ("最近录音与首次共用，删除后仅保留累计次数。" if self.records.shared
                else "保留最近录音和累计次数。")
        info += "\n下次保存的录音将自动锁定为新的首次录音。"
        if not self.confirm_recording("删除首次录音", "永久删除本句的首次录音？", info,
                                      "确认删除", destructive=True):
            return
        try:
            self.records = self.store.delete_first(self.key, first)
            self.refresh_records()
            self.message("首次录音已删除。下次保存的录音将自动锁定为首次录音。")
        except (ValueError, OSError, EOFError, wave.Error):
            self.message("删除失败，请稍后重试。")
