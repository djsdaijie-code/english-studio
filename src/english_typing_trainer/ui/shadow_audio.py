"""Qt input is created only by a user's record command."""
from __future__ import annotations

from array import array
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QObject, QTimer, QUrl, Signal
from PySide6.QtMultimedia import QAudioDecoder, QAudioFormat, QAudioSource, QMediaDevices, QtAudio

from english_typing_trainer.services.shadowing import peaks


def pcm16(raw, fmt):
    """Convert complete native frames to a single signed 16-bit speech channel."""
    channels = fmt.channelCount()
    kind = fmt.sampleFormat()
    if kind == QAudioFormat.Int16 and channels == 1:
        return bytes(raw)
    code = {QAudioFormat.Int16: "h", QAudioFormat.Int32: "i",
            QAudioFormat.Float: "f", QAudioFormat.UInt8: "B"}[kind]
    samples = memoryview(raw).cast(code)
    if channels == 2:
        # Some stereo USB inputs deliver speech only on the right channel.
        values = ((left + right) * .5 for left, right in zip(samples[::2], samples[1::2]))
    else:
        values = samples[::channels]
    if code == "f":
        values = (max(-32768, min(32767, int(x * 32767))) for x in values)
    elif code == "i":
        values = (int(x) >> 16 for x in values)
    elif code == "B":
        values = ((int(x) - 128) << 8 for x in values)
    elif channels == 2:
        values = map(int, values)
    return array("h", values).tobytes()


class Microphone(QObject):
    failed = Signal(str)
    level = Signal(float, object)

    def __init__(self, parent):
        super().__init__(parent)
        self.source = self.device = None
        self.timer = QTimer(self, interval=90)
        self.elapsed = QElapsedTimer()
        self.timer.timeout.connect(self._monitor)
        self.raw = bytearray()
        self.partial = b""

    def start(self):
        self.cancel()
        device = QMediaDevices.defaultAudioInput()
        if device.isNull():
            raise OSError("未找到麦克风，请检查设备和系统权限。")
        # On Windows isFormatSupported() can accept mono even when WASAPI
        # offers only a stereo match. Open the endpoint in its native mix format.
        self.fmt = device.preferredFormat()
        if not self.fmt.isValid() or self.fmt.bytesPerFrame() <= 0:
            raise OSError("无法读取默认麦克风格式，请检查系统的声音输入设备。")
        self.source = QAudioSource(device, self.fmt, self)
        try:
            self.device = self.source.start()
            error = self.source.error()
            # PySide6 6.11 returns QtAudio enums. The legacy QAudio enums
            # compare unequal even when their names and underlying values match.
            if self.device is None or error != QtAudio.Error.NoError:
                detail = error.name if error != QtAudio.Error.NoError else "无输入流"
                raise OSError(f"无法打开麦克风（{detail}）。请检查默认输入设备、独占占用和桌面应用的录音权限。")
            self.device.readyRead.connect(self._read)
        except (RuntimeError, OSError):
            self.cancel()
            raise
        self.elapsed.start()
        self.timer.start()

    def _read(self):
        if self.device is not None:
            data = self.partial + bytes(self.device.readAll())
            end = len(data) - len(data) % self.fmt.bytesPerFrame()
            self.partial = data[end:]
            if end:
                self.raw.extend(pcm16(data[:end], self.fmt))

    def _is_running(self):
        return (self.source is not None and self.source.error() == QtAudio.Error.NoError
                and self.source.state() != QtAudio.State.StoppedState)

    def _monitor(self):
        if not self._is_running():
            self.cancel()
            self.failed.emit("录音中断，请检查麦克风。原录音已保留。")
            return
        rate = self.fmt.sampleRate()
        seconds = len(self.raw) / (rate * 2)
        if not self.raw and self.elapsed.elapsed() > 4000:
            self.cancel()
            self.failed.emit("没有收到音频，请检查麦克风和录音权限。")
            return
        if self.elapsed.elapsed() >= 120000:
            self.cancel()
            self.failed.emit("录音超过两分钟，已取消。原录音已保留。")
            return
        recent_frames = 3 * rate // 2
        self.level.emit(seconds, peaks(self.raw[-2 * recent_frames:]))

    def finish(self):
        try:
            if not self._is_running():
                raise OSError("麦克风未能正常录音。")
            self._read()
            return bytes(self.raw), self.fmt.sampleRate()
        finally:
            self.cancel()

    def cancel(self):
        self.timer.stop()
        self.device = None
        if self.source is not None:
            self.source.stop()
            self.source.deleteLater()
            self.source = None
        self.raw.clear()
        self.partial = b""


class ReferenceWave(QObject):
    ready = Signal(float, object)
    failed = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.decoder = None
        self.path = None

    def clear(self):
        self.path = None
        if self.decoder:
            decoder, self.decoder = self.decoder, None
            decoder.stop()
            decoder.deleteLater()

    def load(self, path: Path):
        if self.path == path:
            return
        self.clear()
        self.path = path
        decoder = self.decoder = QAudioDecoder(self)
        pcm = bytearray()
        rate = 0

        def fail(*_):
            if self.decoder is decoder:
                self.clear()
                self.failed.emit()

        def read():
            nonlocal rate
            if self.decoder is decoder:
                buf = decoder.read()
                if buf.isValid():
                    rate = buf.format().sampleRate()
                    pcm.extend(pcm16(buf.constData(), buf.format()))
                    if len(pcm) > 32_000_000:
                        fail()

        def finish():
            # Decoding may finish after changing sentences or playback speed.
            if self.decoder is decoder:
                if not pcm:
                    fail()
                    return
                if rate <= 0:
                    fail()
                    return
                self.ready.emit(len(pcm) / (2 * rate), peaks(pcm))
                self.decoder = None
                decoder.deleteLater()

        decoder.bufferReady.connect(read)
        decoder.finished.connect(finish)
        decoder.error.connect(fail)
        decoder.setSource(QUrl.fromLocalFile(str(path)))
        decoder.start()
