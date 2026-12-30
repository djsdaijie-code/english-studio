"""Optional course-authored English passages. No edits to on-disk course data."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from english_typing_trainer.courses.errors import CourseValidationError
from english_typing_trainer.courses.paths import resolve_safe_relative


_MAX_BYTES = 64 * 1024


def _clean(text: str) -> str | None:
    # Line wrapping in a text editor must not make Enter or Tab part of the exercise.
    if not isinstance(text, str):
        return None
    passage = " ".join(text.split())
    if not passage.isprintable() or not re.search("[A-Za-z]", passage):
        return None
    if len(passage.encode("utf-8")) > _MAX_BYTES:
        return None
    return passage


def _sidecar(root: Path, relative: str) -> str | None:
    """Ignore malformed optional files without disabling the rest of the course."""
    try:
        path = resolve_safe_relative(root, relative)
        if not path.is_file():
            return None
        with path.open("rb") as stream:
            payload = stream.read(_MAX_BYTES + 1)
        if len(payload) <= _MAX_BYTES:
            return _clean(payload.decode("utf-8-sig"))
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def attach_typing_paragraphs(
    course_path: Path, course: dict[str, Any], units: dict[str, dict[str, Any]]
) -> None:
    """Resolve once per catalog load, in the same order as the lesson browser."""
    root = course_path.parent
    has_passages = (root / "连打").is_dir()
    lessons = [
        lesson
        for level in sorted(course["levels"], key=lambda level: level["order"])
        for unit in sorted(level["units"], key=lambda unit: unit["order"])
        if unit["unit_id"] in units
        for lesson in sorted(units[unit["unit_id"]]["lessons"], key=lambda lesson: lesson["order"])
    ]
    for number, lesson in enumerate(lessons, 1):
        if "typing_paragraph" in lesson:
            text = _clean(lesson["typing_paragraph"])
            if not text:
                raise CourseValidationError(
                    f"lesson {lesson['lesson_id']} has invalid typing_paragraph",
                    path=course_path,
                    course_id=course["course_id"],
                )
        else:
            # 'day' restarts at each unit. Prefer the stable lesson ID, then
            # the whole-course sequence number for packs using 01.txt, 02.txt…
            text = None
            if has_passages:
                text = _sidecar(root, f"连打/{lesson['lesson_id']}.txt")
                if not text:
                    text = _sidecar(root, f"连打/{number:02}.txt")
            if not text and number == 1 and (len(lessons) == 1 or _sidecar(root, "连打/02.txt")):
                # A single-day course can grow by adding 02.txt onwards.
                files = list(root.glob("* - 整段连打.txt"))
                if len(files) == 1:
                    text = _sidecar(root, files[0].name)
        if text:
            lesson["typing_paragraph"] = text
