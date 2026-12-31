"""Local course recordings. A take and its counter are ONE atomic file."""
from __future__ import annotations

import hashlib
import os
import struct
import tempfile
import wave
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QLockFile


def peaks(pcm: bytes, bars: int = 96) -> tuple[float, ...]:
    samples = memoryview(pcm).cast("h")
    if not samples:
        return ()
    step = max(1, len(samples) // bars)
    values = []
    for start in range(0, len(samples), step):
        part = samples[start:start + step]
        values.append(max(max(part), -min(part)))
    scale = max(256, max(values))
    return tuple((v / scale) ** 0.65 for v in values)


@dataclass(frozen=True)
class Take:
    path: Path
    number: int
    date: str
    seconds: float
    samples: tuple[float, ...]


@dataclass(frozen=True)
class Recordings:
    first: Take | None = None
    latest: Take | None = None
    first_deleted: bool = False

    @property
    def count(self):
        return self.latest.number if self.latest else int(self.first_deleted)


def comparison(mode: str, records: Recordings) -> tuple[str, ...]:
    if not records.latest:
        return ()
    if mode == "original":
        return ("standard", "latest")
    if not records.first or records.first == records.latest:
        return ()
    if mode == "growth":
        return ("first", "latest")
    if mode == "full":
        return ("standard", "first", "latest")
    raise ValueError("Unknown comparison")


# An ordinary, playable PCM WAV with a small RIFF chunk following the data.
# Keeping this inside the file avoids split commits between index and audio.
_METADATA = struct.Struct("<4sIQ10s")


def _read(path: Path) -> Take | None:
    if not path.is_file():
        return None
    with path.open("rb") as raw:
        raw.seek(-_METADATA.size, os.SEEK_END)
        tag, length, number, date = _METADATA.unpack(raw.read(_METADATA.size))
        if tag != b"shju" or length != _METADATA.size - 8 or not number:
            raise ValueError("录音信息不完整")
        raw.seek(0)
        with wave.open(raw) as stream:
            frames = stream.getnframes()
            if stream.getnchannels() != 1 or stream.getsampwidth() != 2 or not frames:
                raise ValueError("录音格式异常")
            pcm = stream.readframes(frames)
            if len(pcm) != frames * 2:
                raise ValueError("录音不完整")
            return Take(path, number, date.decode("ascii"), frames / stream.getframerate(), peaks(pcm))


class RecordingStore:
    def __init__(self, data_dir: Path):
        self.root = data_dir / "shadowing"

    def folder(self, key: str) -> Path:
        if not key.strip():
            raise ValueError("缺少课程句子标识")
        return self.root / hashlib.sha256(key.encode()).hexdigest()

    def load(self, key: str) -> Recordings:
        directory = self.folder(key)
        first = _read(directory / "first.wav")
        deleted = first is None and (directory / "first.deleted").is_file()
        return Recordings(first, _read(directory / "latest.wav") or first, deleted)

    def save(self, key: str, pcm: bytes, rate: int) -> Recordings:
        if not 8000 <= rate <= 192000 or len(pcm) % 2 or len(pcm) < rate * 0.4:
            raise ValueError("录音太短，请再读一次。")
        if not any(pcm):
            raise ValueError("未收到声音，请检查麦克风。")
        folder = self.folder(key)
        folder.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(folder / ".write.lock"))
        if not lock.tryLock(200):
            raise OSError("录音正在保存")
        try:
            old = self.load(key)
            target = folder / ("latest.wav" if old.count else "first.wav")
            day = datetime.now().date().isoformat().encode("ascii")
            raw = tempfile.NamedTemporaryFile(dir=folder, delete=False, suffix=".tmp")
            temp = Path(raw.name)
            try:
                with raw:
                    with wave.open(raw, "wb") as stream:
                        stream.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                        stream.writeframes(pcm)
                    raw.write(_METADATA.pack(b"shju", _METADATA.size - 8, old.count + 1, day))
                    size = raw.tell()
                    raw.seek(4)
                    raw.write(struct.pack("<I", size - 8))
                    raw.flush()
                    os.fsync(raw.fileno())
                result = Take(target, old.count + 1, day.decode(), len(pcm) / (2 * rate), peaks(pcm))
                os.replace(temp, target)
                return Recordings(old.first if old.count else result, result, old.first_deleted)
            finally:
                temp.unlink(missing_ok=True)
        finally:
            lock.unlock()

    def delete_first(self, key: str, expected: Take) -> Recordings:
        directory = self.folder(key)
        lock = QLockFile(str(directory / ".write.lock"))
        if not lock.tryLock(200):
            raise OSError("录音正在保存")
        try:
            records = self.load(key)
            if not records.first or records.first != expected:
                raise ValueError("录音已改变，请重新确认。")
            # An empty marker keeps the ordinal even when this was the only file.
            (directory / "first.deleted").touch()
            records.first.path.unlink()
            return Recordings(None, records.latest if records.count > 1 else None, True)
        finally:
            lock.unlock()
