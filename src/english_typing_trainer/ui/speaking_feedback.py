"""Optional feedback for the two immutable snapshots shown by ListeningPanel."""
from __future__ import annotations

import hashlib
from html import escape
import json
import re
import wave

from PySide6.QtCore import QIODevice, QSaveFile, QThreadPool, Qt, Signal, Slot
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..models.settings import ASSESS_MODEL
from ..services.openai_provider import OpenAITextProvider, TranslationProviderError, wave_bytes
from .shadow_tracks import button, group, strip
from .vocabulary_tasks import VocabularyTask


def _fingerprint(take, sentence):
    info = take.path.stat()
    return [take.number, info.st_size, info.st_mtime_ns, hashlib.sha256(sentence.encode()).hexdigest()]


def _score_file(take):
    return take.path.with_suffix(".feedback.json")


def _score(take, sentence):
    if take:
        try:
            stored = json.loads(_score_file(take).read_text("utf-8"))
            result = stored["result"]
            if (stored["identity"] == _fingerprint(take, sentence) and type(result["score"]) is int
                    and 0 <= result["score"] <= 100
                    and all(isinstance(result[key], str) for key in ("pronunciation", "fluency", "tip"))):
                return result
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return None


def _save(take, identity, result):
    output = QSaveFile(str(_score_file(take)))
    data = json.dumps(dict(identity=identity, result=result), ensure_ascii=False).encode()
    if not output.open(QIODevice.WriteOnly) or output.write(data) != len(data) or not output.commit():
        raise OSError("无法保存评测结果")


class SpeakingFeedback(QWidget):
    result_ready = Signal()

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.context = None
        self.jobs = {}
        self.kind = "latest"
        self.first = button("首次", lambda: self.choose("first"))
        self.latest = button("最近", lambda: self.choose("latest"))
        self.submit = button("开始评测", self.manual, "outline", "again")
        self.title = QLabel("口语评测")
        self.setObjectName("speakingFeedback")
        self.title.setObjectName("heading")
        self.status = QLabel()
        self.status.setObjectName("notice")
        self.card = self._build_card()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 10, 0, 6)
        layout.setSpacing(12)
        layout.addWidget(strip(self.title, group(self.first, self.latest), None, self.submit, gap=14))
        layout.addWidget(self.status)
        layout.addWidget(self.card)
        self.hide()

    def _build_card(self):
        card = QFrame()
        card.setObjectName("scoreCard")
        self.caption = QLabel()
        self.caption.setObjectName("scoreCaption")
        self.score = QLabel()
        self.score.setObjectName("scoreValue")
        self.score.setIndent(0)
        self.scale = QLabel("/ 100")
        self.scale.setObjectName("scoreScale")
        value = QHBoxLayout()
        value.setSpacing(12)
        value.addWidget(self.score)
        value.addWidget(self.scale, 0, Qt.AlignBottom)
        self.comparison = QLabel()
        self.comparison.setObjectName("scoreComparison")
        self.delta = QLabel()
        self.delta.setObjectName("scoreDelta")
        self.delta.setToolTip("最近得分与首次得分之差")
        self.change_row = strip(self.comparison, self.delta, gap=14)
        self.change_row.setMinimumHeight(28)
        numbers = QVBoxLayout()
        numbers.setSpacing(0)
        numbers.addWidget(self.caption)
        numbers.addLayout(value)
        numbers.addSpacing(4)
        numbers.addWidget(self.change_row, 0, Qt.AlignLeft)
        numbers.addStretch()
        left = QHBoxLayout()
        left.addStretch()
        left.addLayout(numbers)
        left.addStretch()
        divider = QFrame()
        divider.setObjectName("scoreDivider")
        divider.setFixedWidth(1)
        self.notes = {}
        details = QGridLayout()
        details.setContentsMargins(0, 6, 0, 6)
        details.setHorizontalSpacing(36)
        details.setVerticalSpacing(14)
        details.setColumnStretch(1, 1)
        for i, (key, text) in enumerate((("pronunciation", "发音"), ("fluency", "流畅度"), ("tip", "练习建议"))):
            label = QLabel(text)
            label.setObjectName("scoreLabel")
            note = QLabel()
            note.setObjectName("scoreNote")
            note.setTextFormat(Qt.RichText if key == "tip" else Qt.PlainText)
            note.setWordWrap(True)
            note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            self.notes[key] = note
            details.addWidget(label, i, 0)
            details.addWidget(note, i, 1)
        row = QHBoxLayout(card)
        row.setContentsMargins(18, 14, 24, 14)
        row.setSpacing(32)
        row.addLayout(left, 30)
        row.addWidget(divider)
        row.addLayout(details, 70)
        return card

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = event.size().width() < 1100
        if self.score.property("compact") != compact:
            self.score.setProperty("compact", compact)
            self.score.style().unpolish(self.score)
            self.score.style().polish(self.score)
            self.score.updateGeometry()
            self.card.layout().setSpacing(14 if compact else 32)

    def _display_score(self, result, other):
        latest = self.kind == "latest"
        self.caption.setText("本次得分" if latest else "首次得分")
        self.score.setText(str(result["score"]))
        self.score.setAccessibleName(f"{self.caption.text()} {result['score']} 分，满分 100 分")
        self.change_row.setVisible(other is not None)
        self.delta.setVisible(latest and other is not None)
        if other is not None:
            self.comparison.setText(f"{'首次' if latest else '最近'} {other['score']} 分")
            if latest:
                diff = result["score"] - other["score"]
                self.delta.setText(f"↑ {diff} 分" if diff > 0 else f"↓ {-diff} 分" if diff < 0 else "持平")
                self.delta.setObjectName("scoreDrop" if diff < 0 else "scoreDelta")
                self.delta.style().unpolish(self.delta)
                self.delta.style().polish(self.delta)
        self.notes["pronunciation"].setText(result["pronunciation"])
        self.notes["fluency"].setText(result["fluency"])
        # Only our markup can enter the rich label, even for cached provider output.
        pieces = re.split(r"([A-Za-z]+(?:[ '\-’][A-Za-z]+)*)", result["tip"])
        self.notes["tip"].setText("".join(
            f'<b style="color:{self.panel.accent}">{escape(piece)}</b>' if i % 2 else escape(piece)
            for i, piece in enumerate(pieces)
        ).replace("\n", "<br>"))

    def choose(self, kind):
        self.kind = kind
        self.refresh()

    def refresh(self):
        panel = self.panel
        if not self.context or panel.mode != "speak":
            self.hide()
            return
        settings = self.context.settings_service.get_settings()
        if settings.speaking_provider != "openai":
            self.hide()
            return
        self.show()
        tracks = panel.records
        self.first.setEnabled(bool(tracks.first))
        self.latest.setEnabled(bool(tracks.latest))
        if not tracks.first:
            self.kind = "latest"
        self.first.setChecked(self.kind == "first")
        self.latest.setChecked(self.kind == "latest")
        take = getattr(tracks, self.kind)
        busy = bool(take and (take.path, take.number) in self.jobs)
        self.submit.setEnabled(bool(take) and not busy)
        result = _score(take, panel.original)
        self.submit.setText("评测中…" if busy else "重新评测" if result else "开始评测")
        self.card.setVisible(result is not None)
        self.status.setVisible(result is None)
        if result:
            other = None
            if tracks.first != tracks.latest:
                other = _score(tracks.first if self.kind == "latest" else tracks.latest, panel.original)
            self._display_score(result, other)
        else:
            self.score.clear()
            if take:
                self.status.setText(f"第 {take.number} 次 · {'正在评测' if busy else '尚未评测'}")
            else:
                self.status.setText("录音后可评测发音和流畅度。自动评测" + ("已开启" if settings.auto_assess else "已关闭"))

    def after_save(self):
        self.choose("latest")
        if self.context:
            settings = self.context.settings_service.get_settings()
            if settings.speaking_provider == "openai" and settings.auto_assess:
                self._start()

    def manual(self):
        take = getattr(self.panel.records, self.kind)
        if not take or self.panel.recording:
            return
        confirmed = self.panel.confirm_recording(
            "口语评测", f"评测第 {take.number} 次录音？",
            "仅将这段录音和目标英文句发送给 OpenAI。\n评测可能产生费用，不影响掌握状态或打卡。",
            self.submit.text(),
        )
        if confirmed and take == getattr(self.panel.records, self.kind):
            self._start()

    def _start(self):
        panel = self.panel
        take = getattr(panel.records, self.kind)
        if not take or panel.recording or (take.path, take.number) in self.jobs:
            return
        if self.context.settings_service.get_settings().speaking_provider != "openai":
            return
        sentence = panel.original
        try:
            provider = OpenAITextProvider(self.context.openai_credential_store.get() or "", model=ASSESS_MODEL,
                                          timeout=60)
            identity = _fingerprint(take, sentence)
            # Snapshot before dispatch. Strip local recording metadata (date and attempt).
            with wave.open(str(take.path)) as wav:
                if wav.getnframes() > 121 * wav.getframerate() or wav.getsampwidth() != 2 or wav.getnchannels() != 1:
                    raise ValueError()
                audio = wave_bytes(wav.readframes(wav.getnframes()), wav.getframerate())
            if _fingerprint(take, sentence) != identity:
                raise ValueError()
        except TranslationProviderError as exc:
            panel.message(str(exc))
            return
        except (OSError, EOFError, ValueError, wave.Error):
            panel.message("未发送录音，请检查已保存的录音和 OpenAI 凭据。")
            return

        def evaluate():
            try:
                return take, sentence, identity, provider.assess(sentence, audio), ""
            except TranslationProviderError as exc:
                return take, sentence, identity, None, str(exc)
            except Exception:
                return take, sentence, identity, None, "评测未完成，原录音已保留。"

        job = VocabularyTask(evaluate)
        self.jobs[take.path, take.number] = job
        job.signals.completed.connect(self._finish)
        self.refresh()
        QThreadPool.globalInstance().start(job)

    @Slot(object)
    def _finish(self, payload):
        take, sentence, identity, result, error = payload
        self.jobs.pop((take.path, take.number), None)
        try:
            if _fingerprint(take, sentence) != identity:
                return
            if result:
                _save(take, identity, result)
        except FileNotFoundError:
            return
        except OSError:
            error = "评测结果未能保存，原录音不受影响。"
        panel = self.panel
        if panel.mode == "speak" and panel.original == sentence and take in (panel.records.first, panel.records.latest):
            self.refresh()
            if error and not panel.recording:
                panel.message(error)
            elif result and not panel.recording and take == getattr(panel.records, self.kind):
                self.result_ready.emit()
