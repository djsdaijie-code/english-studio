from __future__ import annotations

import os
import wave
from pathlib import Path

import pytest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.services.shadowing import RecordingStore, comparison
from english_typing_trainer.ui.main_window import MainWindow


def clip(value=1):
    return b"".join((i * value).to_bytes(2, "little", signed=True) for i in range(4000))


def test_first_is_locked_latest_is_atomic_and_sentence_keys_are_isolated(tmp_path, monkeypatch):
    store = RecordingStore(tmp_path)
    first = store.save("one", clip(), 8000)
    assert first.first is first.latest
    assert first.count == 1 and first.first.seconds == .5
    assert comparison("growth", first) == comparison("full", first) == ()
    assert comparison("original", first) == ("standard", "latest")
    original = first.first.path.read_bytes()
    second = store.save("one", clip(2), 8000)
    assert second.latest != second.first
    assert second.count == 2
    old = second.latest.path.read_bytes()
    for invalid in (b"", b"abc", b"\0" * 8000):
        with pytest.raises(ValueError):
            store.save("one", invalid, 8000)
    with monkeypatch.context() as patch:
        def full(*_):
            raise OSError("space")
        patch.setattr(os, "replace", full)
        with pytest.raises(OSError):
            store.save("one", clip(3), 8000)
    assert second.latest.path.read_bytes() == old
    assert RecordingStore(tmp_path).load("one") == second
    third = store.save("one", clip(3), 8000)
    assert third.first.path.read_bytes() == original
    assert len(list(store.folder("one").iterdir())) == 2
    assert third.count == 3
    with wave.open(str(third.latest.path)) as reader:
        assert reader.readframes(4000) == clip(3)
    assert not store.load("two").count
    assert store.save("two", clip(4), 8000).first.path != third.first.path
    assert RecordingStore(tmp_path).load("one") == third
    without_first = store.delete_first("one", third.first)
    assert without_first.count == 3 and without_first.first is None
    fourth = store.save("one", clip(4), 8000)
    assert fourth.shared and fourth.first.number == fourth.count == 4
    assert not fourth.first_deleted and not third.latest.path.exists()
    assert RecordingStore(tmp_path).load("one") == fourth
    assert comparison("full", fourth) == ()
    fifth = store.save("one", clip(5), 8000)
    assert fifth.first == fourth.first and fifth.latest.number == 5
    assert comparison("growth", fifth) == ("first", "latest")
    assert comparison("full", fifth) == ("standard", "first", "latest")


@pytest.mark.parametrize("has_latest", [False, True])
def test_reset_handles_legacy_deletion_failure_and_repeated_deletes(tmp_path, has_latest, monkeypatch):
    store = RecordingStore(tmp_path)
    initial = store.save("one", clip(), 8000)
    if has_latest:
        store.save("one", clip(2), 8000)
    store.delete_first("one", initial.first)
    marker = store.folder("one") / "first.deleted"
    marker.write_bytes(b"")  # 2.16.3 left this marker empty.
    waiting = RecordingStore(tmp_path).load("one")
    assert waiting.first_deleted and waiting.count == (2 if has_latest else 1)
    assert bool(waiting.latest) == has_latest
    if has_latest:
        previous = waiting.latest.path.read_bytes()

    with monkeypatch.context() as patch:
        def fail(*_):
            raise OSError("no space")
        patch.setattr(os, "replace", fail)
        with pytest.raises(OSError, match="no space"):
            store.save("one", clip(3), 8000)
    assert store.load("one") == waiting
    if has_latest:
        assert waiting.latest.path.read_bytes() == previous

    for number in range(waiting.count + 1, waiting.count + 4):
        reset = RecordingStore(tmp_path).save("one", clip(number), 8000)
        assert reset.shared and reset.count == reset.first.number == number
        assert not marker.exists() and store.load("one") == reset
        with wave.open(str(reset.first.path)) as audio:
            assert audio.readframes(4000) == clip(number)
        cleared = store.delete_first("one", reset.first)
        assert not cleared.first and not cleared.latest and cleared.count == number
        assert RecordingStore(tmp_path).load("one") == cleared


def test_previous_latest_cannot_reappear_after_reset(tmp_path, monkeypatch):
    store = RecordingStore(tmp_path)
    store.save("one", clip(), 8000)
    second = store.save("one", clip(2), 8000)
    store.delete_first("one", second.first)
    # Simulate a Windows player still holding the previous latest file.
    unlink = Path.unlink
    def busy(path, *args, **kwargs):
        if path == second.latest.path:
            raise PermissionError("in use")
        return unlink(path, *args, **kwargs)
    monkeypatch.setattr(Path, "unlink", busy)
    third = store.save("one", clip(3), 8000)
    assert second.latest.path.exists() and RecordingStore(tmp_path).load("one") == third
    store.delete_first("one", third.first)
    assert store.load("one").count == 3 and store.load("one").latest is None
    assert store.save("one", clip(4), 8000).first.number == 4


@pytest.fixture
def lesson(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    ctx = build_app_context(data_dir=tmp_path, credential_store=MemoryCredentialStore(),
                            tts_credential_store=MemoryCredentialStore())
    window = MainWindow(ctx)
    window.show()
    window._start_course_lesson("ai-large-models", "ai-l1-u01-d01", "manual")
    view = window.sentence_practice_view
    app.processEvents()
    panel = view.listening
    mic_calls = []
    monkeypatch.setattr(panel.mic, "start", lambda: mic_calls.append("start"))
    monkeypatch.setattr(panel.mic, "cancel", lambda: mic_calls.append("cancel"))
    monkeypatch.setattr(panel.mic, "finish", lambda: (clip(1), 8000))
    try:
        yield window, view, panel, mic_calls
    finally:
        window.current_practice_saved = True
        window.current_course_session = None
        window.close()
        app.processEvents()
        ctx.database.close()


def test_assessment_scrolls_into_view_without_touching_input_or_mic(lesson):
    from dataclasses import replace
    from english_typing_trainer.ui.speaking_feedback import _fingerprint

    window, view, panel, mic = lesson
    fb = panel.feedback
    settings = fb.context.settings_service
    settings.save_settings(replace(settings.get_settings(), speaking_provider="openai"))
    window.resize(1280, 740)
    QTest.keyClicks(view.input_edit, "Start ")
    view.listen_button.click()
    QTest.qWait(50)
    panel.records = panel.store.save(panel.key, clip(), 8000)
    take = panel.records.latest
    fb.refresh()
    result = dict(score=100, pronunciation="清楚", fluency="流畅", tip="连读 try again，注意重音。")
    fb._finish((take, panel.original, _fingerprint(take, panel.original), result, ""))
    QTest.qWait(50)
    viewport = view.listen_scroll.viewport()
    position = fb.score.mapTo(viewport, fb.score.rect().topLeft())
    assert fb.score.isVisible() and position.y() >= 0
    assert position.y() + fb.score.height() <= viewport.height()
    assert fb.score.font().pixelSize() > fb.caption.font().pixelSize() * 3
    assert not mic and view.input_edit.toPlainText() == "Start "
    for theme in ("dark", "light"):
        panel.theme(theme)
        QTest.qWait(20)
        assert fb.score.text() == "100" and fb.card.isVisible()
        assert not view.listen_scroll.horizontalScrollBar().maximum()
        assert all(note.height() >= note.heightForWidth(note.width()) for note in fb.notes.values())


def test_switch_keeps_typed_text_timing_and_draft_keys(lesson, monkeypatch):
    window, v, p, mic = lesson
    QTest.keyClicks(v.input_edit, "Start ")
    assert v.input_edit.toPlainText() == "Start "
    assert not mic
    v.listen_button.click()
    QApplication.processEvents()
    assert not mic and p.mode == "speak" and p.isVisible()
    initial = v.current_snapshot()
    QTest.keyClick(p, Qt.Key_R)
    assert p.recording and mic == ["start"]
    QTest.keyClick(p, Qt.Key_Escape)
    assert not p.recording and p.records.count == 0 and mic[-1] == "cancel"
    p.tracks["latest"].action.click()
    QTest.keyClick(p, Qt.Key_Space)
    assert not p.recording and p.records.count == 1
    p.hide_text.click()
    assert p.source.isHidden() and p.chinese.isVisible()
    p.star.click()
    p.star.click()
    assert [s.generated_text for s in p.favorites.list_sentences()] == [p.original]
    p.choices["growth"].click()
    QTest.keyClick(p, Qt.Key_Space)
    assert "同一条" in p.notice.text()
    QTest.keyClick(p, Qt.Key_Tab)
    QTest.keyClicks(v.notebook.editor, "R r")
    QTest.keyClick(v.notebook.editor, Qt.Key_Tab)
    assert v.notebook.editor.toPlainText() == "R r"
    assert p.hasFocus() and mic.count("start") == 2
    QTest.keyClick(p, Qt.Key_Return)
    assert not p.records.count and p.index == 1
    assert v.learning.current_index == 0 and not v.learning.attempts
    p.dictate.click()
    assert p.extra_input.isVisible()
    QTest.keyClicks(p.extra_input, "r r")
    v.return_typing.click()
    assert v.input_edit.toPlainText() == "Start "
    v.listen_button.click()
    assert p.records.count == 1 and p.index == 0
    p.dictate.click()
    assert p.source.isHidden() and not p.extra_dictation
    p.hint_button.click()
    assert p.prompt.text() == "a" and v.input_edit.toPlainText() == "Start "
    p.hide_text.click()
    assert p.source.isVisible()
    requests = []
    monkeypatch.setattr(window, "_request_speech_internal", lambda *a, **kw: requests.append(a))
    p.tracks["standard"].action.group.button(0).click()
    assert v.speech_controls.speed == .8
    assert len(requests) == 1 and requests[0][:2] == ("Start a new chat.", .8)
    p.stop()
    QTest.keyClick(v.input_edit, Qt.Key_R, Qt.ControlModifier)
    assert len(requests) == 2 and requests[1][:2] == ("Start a new chat.", .8)
    current = v.current_snapshot()
    assert current.elapsed_active_seconds == initial.elapsed_active_seconds
    assert current.error_keystrokes == initial.error_keystrokes
    QTest.keyClicks(v.input_edit, "a new chat.")
    assert not p.mode and len(v.learning.attempts) == 1
    v.listen_button.click()
    p.dictate.click()
    assert p.extra_dictation and p.extra_input.isVisible()
    QTest.keyClicks(p.extra_input, "Start a new chat.")
    QTest.keyClick(p.extra_input, Qt.Key_Return)
    assert p.extra_input.text() == "Start a new chat." and "正确" in p.notice.text()
    assert len(v.learning.attempts) == 1
    p.speak.click()
    p.next.click()
    assert v.learning.current_index == 1 and p.index == 1 and len(v.learning.attempts) == 1
    v.return_typing.click()
    QTest.keyClicks(v.input_edit, "r ")
    assert v.input_edit.toPlainText() == "r " and mic.count("start") == 2


def test_r_toggles_recording_once_per_press(lesson):
    _, view, panel, mic = lesson
    QTest.keyClicks(view.input_edit, "Star")
    assert not mic
    view.listen_button.click()
    QTest.keyClick(panel, Qt.Key_R)
    assert panel.recording and "按 R 或空格" in panel.notice.text()

    def held_r():
        repeat = QKeyEvent(QEvent.KeyPress, Qt.Key_R, Qt.NoModifier, "r", True, 2)
        QApplication.sendEvent(panel, repeat)

    held_r()
    QTest.keyClick(panel, Qt.Key_Return)
    assert panel.recording and panel.records.count == 0
    QTest.keyClick(panel, Qt.Key_R)
    held_r()
    assert not panel.recording and mic == ["start"]
    assert panel.store.load(panel.key).count == 1
    first = panel.records.first
    QTest.keyClick(panel, Qt.Key_R)
    QTest.keyClick(panel, Qt.Key_R)
    assert not panel.recording and panel.records.count == 2 and panel.records.first == first
    QTest.keyClick(panel, Qt.Key_R)
    QTest.keyClick(panel, Qt.Key_Escape)
    assert not panel.recording and panel.store.load(panel.key).count == 2
    assert view.input_edit.toPlainText() == "Star" and not view.learning.attempts


@pytest.mark.parametrize(("theme", "color"), [("light", "#ffffff"), ("dark", "#202d29")])
def test_recording_dialog_is_opaque_and_defaults_to_cancel(lesson, theme, color, monkeypatch):
    from dataclasses import replace
    _, view, panel, _ = lesson
    settings = panel.feedback.context.settings_service
    settings.save_settings(replace(settings.get_settings(), speaking_provider="openai"))
    view.listen_button.click()
    panel.theme(theme)
    panel.records = panel.store.save(panel.key, clip(), 8000)
    panel.refresh_records()
    submissions = []
    monkeypatch.setattr(panel.feedback, "_start", lambda: submissions.append(True))
    seen = []

    def inspect():
        box = QApplication.activeModalWidget()
        try:
            surface = box.grab().toImage().pixelColor(2, 2)
            foreground = box.palette().windowText().color()
            seen.append((surface.name(), surface.alpha(), foreground.lightness() > surface.lightness(),
                         box.button(QMessageBox.Yes).text(), box.defaultButton().text()))
        finally:
            QTest.keyClick(box, Qt.Key_Return)

    QTimer.singleShot(0, inspect)
    panel.feedback.submit.click()
    QTimer.singleShot(0, inspect)
    panel.tracks["first"].action.click()
    assert seen == [(color, 255, theme == "dark", text, "取消") for text in ("开始评测", "确认删除")]
    assert not submissions and panel.store.load(panel.key).first is not None


def test_next_saved_take_becomes_first_after_reset(lesson, monkeypatch):
    _, view, panel, _ = lesson
    view.listen_button.click()
    for n in (1, 2):
        panel.records = panel.store.save(panel.key, clip(n), 8000)
    panel.refresh_records()
    first = panel.tracks["first"]
    latest = panel.tracks["latest"]
    old = panel.records.latest
    QTimer.singleShot(0, lambda: QApplication.activeModalWidget().button(QMessageBox.Yes).click())
    first.action.click()
    assert "下次录音" in first.details.text() and not first.play.isEnabled()
    assert panel.records.latest == old and panel.records.count == 2
    QTest.keyClick(panel, Qt.Key_R)
    QTest.keyClick(panel, Qt.Key_Escape)
    assert panel.records.first_deleted and panel.store.load(panel.key).latest == old
    for n in (3, 4):
        monkeypatch.setattr(panel.mic, "finish", lambda: (clip(n), 8000))
        QTest.keyClick(panel, Qt.Key_R)
        QTest.keyClick(panel, Qt.Key_R)
        assert panel.records == panel.store.load(panel.key)
        assert panel.records.count == n and panel.records.first.number == 3
        assert first.play.isEnabled() and first.action.text() == "已锁定"
        assert f"第 {n} 次" in latest.details.text()
        assert ("共用" in latest.details.toolTip()) == (n == 3)
    assert comparison("growth", panel.records) == ("first", "latest")


def test_record_failure_cancel_delete_and_return(lesson, monkeypatch):
    window, v, p, mic = lesson
    v.listen_button.click()
    p.tracks["latest"].action.click()
    p.tracks["latest"].action.click()
    old = p.records
    assert old.first is not None
    p.toggle_record()
    v.begin_lookup()
    assert not p.recording and mic[-1] == "cancel"
    v.end_lookup()
    p.toggle_record()
    monkeypatch.setattr(p.mic, "finish", lambda: (b"", 8000))
    p.toggle_record()
    assert not p.recording and p.records == old and "太短" in p.notice.text()
    QTimer.singleShot(0, lambda: QTest.keyClick(QApplication.activeModalWidget(), Qt.Key_Escape))
    p.tracks["first"].action.click()
    assert p.store.load(p.key) == old
    QTimer.singleShot(0, lambda: QApplication.activeModalWidget().button(QMessageBox.Yes).click())
    p.tracks["first"].action.click()
    deleted = p.store.load(p.key)
    assert deleted.count == 1 and not deleted.latest and not old.first.path.exists()
    p.toggle_record()
    v.return_typing.click()
    assert not p.recording and not p.mode and mic[-1] == "cancel"
    v.listen_button.click()
    assert p.records.count == 1 and not p.records.first
    def unavailable():
        raise OSError("麦克风不可用")
    monkeypatch.setattr(p.mic, "start", unavailable)
    QTest.keyClick(p, Qt.Key_R)
    assert not p.recording and "麦克风" in p.notice.text()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_replay_and_recording_tooltips_have_readable_background(lesson, theme):
    from PySide6.QtGui import QHelpEvent
    _, view, panel, mic = lesson
    view.listen_button.click()
    view._lesson_theme(theme)
    QApplication.processEvents()

    def check_tip(button):
        center = button.rect().center()
        QApplication.sendEvent(button, QHelpEvent(QEvent.ToolTip, center, button.mapToGlobal(center)))
        tip = next(w for w in QApplication.topLevelWidgets() if w.windowType() == Qt.ToolTip and w.isVisible())
        try:
            assert tip.text() == button.toolTip() and tip.text()
            surface = tip.grab().toImage().pixelColor(4, 4)
            ink = tip.palette().toolTipText().color()
            assert surface.alpha() == 255
            assert (ink.lightness() > surface.lightness()) == (theme == "dark")
            assert abs(surface.lightness() - ink.lightness()) > 120
        finally:
            tip.hide()
            QApplication.processEvents()

    rates = panel.tracks["standard"].action
    original = rates.speed
    for i in range(3):
        check_tip(rates.group.button(i))
    check_tip(panel.tracks["latest"].action)
    assert rates.speed == original and not mic
    view.return_typing.click()
    check_tip(view.speech_controls.speed_buttons.group.button(0))


def test_rate_replays_from_start_follows_sentences_and_leaves_recording_alone(lesson, monkeypatch):
    from types import SimpleNamespace

    window, v, panel, mic = lesson
    rates = v.speech_controls.speed_buttons
    assert [b.text() for b in rates.group.buttons()] == ["0.8×", "1.0×", "1.2×"]
    assert rates.speed == window.settings.tts_speed == 1.0
    service = window.context.tts_service
    calls = []

    def cached(ref, req):
        return SimpleNamespace(cache_key="cached", file_path=Path(str(req.speed)))

    def play(path):
        calls.append((window.audio_playback.current_path, path))
        window.audio_playback.current_path = path

    monkeypatch.setattr(service, "get_cached_course", cached)
    monkeypatch.setattr(service, "mark_played", lambda key: None)
    monkeypatch.setattr(window.audio_playback, "toggle", play)
    monkeypatch.setattr(panel.decoder, "load", lambda path: None)
    QTest.keyClicks(v.input_edit, "Sta")
    for _ in range(2):
        QTest.mouseClick(rates.group.button(0), Qt.LeftButton)
        QApplication.processEvents()
        assert rates.speed == .8 and v.input_edit.hasFocus()
    assert calls == [(None, Path("0.8"))] * 2
    assert v.input_edit.toPlainText() == "Sta" and not v.learning.attempts
    v.listen_button.click()
    assert panel.speed == .8 and len(calls) == 2
    action = panel.tracks["standard"].action
    action.group.button(2).click()
    assert panel.active == "standard" and panel.speed == rates.speed == 1.2
    assert calls[-1] == (None, Path("1.2"))
    panel.toggle_record()
    assert panel.recording and not action.isEnabled()
    action.group.button(0).click()
    assert panel.recording and panel.speed == 1.2 and len(calls) == 3
    panel.cancel_record()
    panel.next.click()
    assert panel.index == 1 and panel.speed == 1.2 and len(calls) == 3
    v.return_typing.click()
    assert rates.speed == 1.2 and v.input_edit.toPlainText() == "Sta"
    assert window.context.settings_service.get_settings().tts_speed == 1.0
    assert window.context.settings_service.get_sentence_speed() == 1.2
    assert mic == ["start", "cancel"]


def test_speed_switch_discards_late_audio_and_errors(lesson, monkeypatch):
    from types import SimpleNamespace
    from english_typing_trainer.ui import main_window

    window, v, _, _ = lesson
    workers, played = [], []
    monkeypatch.setattr(main_window, "MiniMaxTTSProvider", lambda *args, **kwargs: object())
    monkeypatch.setattr(window._thread_pool, "start", workers.append)
    monkeypatch.setattr(window.audio_playback, "toggle", played.append)
    monkeypatch.setattr(window.context.tts_service, "mark_played", lambda key: None)
    for i in (0, 2, 0):
        v.speech_controls.speed_buttons.group.button(i).click()
    assert [w.request.speed for w in workers] == [.8, 1.2, .8]
    workers[1].signals.failed.emit(workers[1].request, ValueError("过时的语音错误"))
    assert v.speech_controls.status_label.text() == "正在准备语音"
    for i in (2, 0):
        workers[i].signals.completed.emit(workers[i].request, SimpleNamespace(cache_key="test", file_path=i))
    assert played == [2]


def test_sentence_speed_across_window_restart_and_explicit_default(tmp_path):
    from dataclasses import replace

    app = QApplication.instance() or QApplication([])
    for expected in (1.0, .8, 1.2):
        ctx = build_app_context(data_dir=tmp_path, credential_store=MemoryCredentialStore(),
                                tts_credential_store=MemoryCredentialStore())
        window = MainWindow(ctx)
        try:
            window._start_course_lesson("ai-large-models", "ai-l1-u01-d01", "manual")
            controls = window.sentence_practice_view.speech_controls
            assert controls.speed == expected
            if expected == 1.0:
                controls.speed_buttons.group.button(0).click()
                ctx.settings_service.save_settings(replace(window.settings, show_live_stats=False))
            elif expected == .8:
                assert window.settings.tts_speed == 1.0
                ctx.settings_service.save_settings(replace(window.settings, tts_speed=1.2))
        finally:
            window.current_practice_saved = True
            window.current_course_session = None
            window.close()
            app.processEvents()
            ctx.database.close()


def test_comparison_order_end_only_and_stale_events(lesson, monkeypatch):
    window, v, p, mic = lesson
    v.listen_button.click()
    shots = []
    for n in (1, 2):
        p.records = p.store.save(p.key, clip(n), 8000)
    p.refresh_records()
    monkeypatch.setattr(window, "_request_speech_internal", lambda *a, **kw: shots.append("standard"))
    monkeypatch.setattr(window.audio_playback, "toggle", lambda path: shots.append(Path(path).stem))
    for mode, expected in (("original", ["standard","latest"]), ("growth", ["first","latest"]),
                           ("full", ["standard","first","latest"])):
        shots.clear()
        p.choices[mode].click()
        p.compare.click()
        p.media_changed(QMediaPlayer.LoadedMedia)
        assert shots == expected[:1]
        for k in expected:
            assert p.active == k
            p.media_changed(QMediaPlayer.EndOfMedia)
            QApplication.processEvents()
        assert shots == expected and not p.active
    shots.clear()
    p.compare.click()
    p.media_changed(QMediaPlayer.EndOfMedia)
    p.stop()
    QApplication.processEvents()
    assert shots == ["standard"] and not p.pending
    p.compare.click()
    p.set_state("error", "无法播放")
    assert not p.active and not p.pending and p.notice.text() == "无法播放"
    assert not mic


@pytest.mark.parametrize("stereo", [False, True], ids=["mono-int16", "stereo-float"])
def test_microphone_pulls_only_after_explicit_start_and_releases_device(monkeypatch, stereo):
    from array import array

    from PySide6.QtCore import QByteArray, QBuffer, QIODevice
    from PySide6.QtMultimedia import QAudioFormat, QtAudio
    from english_typing_trainer.ui import shadow_audio

    app = QApplication.instance() or QApplication([])
    events = []
    rate = 48000 if stereo else 8000
    if stereo:
        # Right channel only, split the first sample across two reads.
        native = array("f", [0.0, .5, 0.0, -.5] * (rate // 4)).tobytes()
        expected = array("h", [8191, -8191] * (rate // 4)).tobytes()
    else:
        native = expected = clip(4)
    data = QByteArray(native[:3])

    class Device:
        @staticmethod
        def defaultAudioInput():
            events.append("requested")
            return Device()

        def isNull(self):
            return False

        def preferredFormat(self):
            fmt = QAudioFormat()
            fmt.setSampleRate(rate)
            fmt.setChannelCount(2 if stereo else 1)
            fmt.setSampleFormat(QAudioFormat.Float if stereo else QAudioFormat.Int16)
            return fmt

        def isFormatSupported(self, fmt):
            return True

    class Input:
        def __init__(self, device, fmt, parent):
            assert fmt == device.preferredFormat()
            self.buf = QBuffer(data)

        def start(self):
            events.append("start")
            self.buf.open(QIODevice.ReadOnly)
            return self.buf

        def stop(self):
            events.append("stop")
            self.buf.close()

        def state(self):
            return QtAudio.State.ActiveState

        def error(self):
            return QtAudio.Error.NoError

        def deleteLater(self):
            self.buf.deleteLater()

    monkeypatch.setattr(shadow_audio, "QAudioSource", Input)
    monkeypatch.setattr(shadow_audio, "QMediaDevices", Device)
    mic = shadow_audio.Microphone(app)
    assert not events
    mic.start()
    levels = []
    mic.level.connect(lambda seconds, peaks: levels.append((seconds, peaks)))
    mic.device.readyRead.emit()
    data.append(native[3:])
    mic.device.readyRead.emit()
    mic._monitor()
    assert levels[0][0] == .5 and max(levels[0][1]) == 1
    assert mic.finish() == (expected, rate)
    assert events == ["requested", "start", "stop"]
    assert not mic.timer.isActive() and not mic.raw and mic.source is None
    mic.start()
    mic.cancel()
    assert events[-1] == "stop" and not mic.raw
    mic.start()
    mic.source.state = lambda: QtAudio.State.StoppedState
    with pytest.raises(OSError, match="未能正常录音"):
        mic.finish()
    assert mic.source is None and not mic.timer.isActive()
    monkeypatch.setattr(Input, "error", lambda self: QtAudio.Error.OpenError)
    with pytest.raises(OSError, match="OpenError"):
        mic.start()
    assert events[-1] == "stop" and mic.source is None and mic.device is None
    mic.deleteLater()
