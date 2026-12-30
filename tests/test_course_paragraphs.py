from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
import shutil

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.courses.paths import default_courses_root
from english_typing_trainer.courses.repository import CourseRepository
from english_typing_trainer.services.course_learning import lesson_typing_paragraph
from english_typing_trainer.services.credential_store import MemoryCredentialStore
from english_typing_trainer.ui.course_page import CoursePage


COURSE = "ai-large-models"
FIRST = "ai-l1-u01-d01"
SECOND = "ai-l1-u01-d02"


@pytest.fixture()
def course_dir(tmp_path: Path) -> Path:
    # Each test supplies its own passages, including the legacy no-passage case.
    root = shutil.copytree(
        default_courses_root(), tmp_path / "courses",
        ignore=shutil.ignore_patterns("连打", "* - 整段连打.txt"),
    )
    return root / COURSE


def _document(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _first_unit(course_dir):
    return course_dir / "units" / "unit-01-foundations.json"


def test_authored_paragraph_precedence_across_units_and_reload(course_dir):
    folder = course_dir / "连打"
    folder.mkdir()
    (folder / "01.txt").write_text("First numbered exercise.", encoding="utf-8")
    (folder / f"{FIRST}.txt").write_text("A stable ID wins.", encoding="utf-8")
    (folder / "02.txt").write_text("Second day.", encoding="utf-8")
    (folder / "08.txt").write_text("Another unit starts.", encoding="utf-8-sig")

    repo = CourseRepository(course_dir.parent)
    assert repo.get_lesson(COURSE, FIRST).typing_paragraph == "A stable ID wins."
    assert repo.get_lesson(COURSE, SECOND).typing_paragraph == "Second day."
    assert repo.get_lesson(COURSE, "ai-l1-u02-d01").typing_paragraph == "Another unit starts."
    assert repo.get_lesson(COURSE, "ai-l1-u02-d02").typing_paragraph is None

    unit = _document(_first_unit(course_dir))
    unit["lessons"][0]["typing_paragraph"] = "  Read this.  Then try again.  "
    unit["lessons"].reverse()
    _save(_first_unit(course_dir), unit)
    repo.reload()
    assert repo.get_lesson(COURSE, FIRST).typing_paragraph == "Read this. Then try again."
    assert repo.get_lesson(COURSE, SECOND).typing_paragraph == "Second day."


@pytest.mark.parametrize("bad", [[], "", " \t", "No\x00control", "12345"])
def test_invalid_authored_text_does_not_disable_other_courses(course_dir, bad):
    unit = _document(_first_unit(course_dir))
    unit["lessons"][0]["typing_paragraph"] = bad
    _save(_first_unit(course_dir), unit)
    catalog = CourseRepository(course_dir.parent).load_catalog()
    assert len(catalog.courses) == 2
    assert len(catalog.failures) == 1
    assert "typing_paragraph" in catalog.failures[0].reason


def test_legacy_text_is_never_repeated_on_other_days(course_dir):
    (course_dir / "Trial - 整段连打.txt").write_text("Original day.", encoding="utf-8")
    repo = CourseRepository(course_dir.parent)
    assert repo.get_lesson(COURSE, FIRST).typing_paragraph is None
    folder = course_dir / "连打"
    folder.mkdir()
    (folder / "02.txt").write_text("Second day.", encoding="utf-8")
    (folder / "03.txt").write_bytes(b"\xff\xfe")
    (folder / "04.txt").write_bytes(b"A" * 65537)
    repo.reload()
    assert repo.get_lesson(COURSE, FIRST).typing_paragraph == "Original day."
    assert repo.get_lesson(COURSE, SECOND).typing_paragraph == "Second day."
    assert repo.get_lesson(COURSE, "ai-l1-u01-d03").typing_paragraph is None
    assert repo.get_lesson(COURSE, "ai-l1-u01-d04").typing_paragraph is None
    (course_dir / "Another - 整段连打.txt").write_text("Ambiguous.", encoding="utf-8")
    repo.reload()
    assert repo.get_lesson(COURSE, FIRST).typing_paragraph is None


def test_single_lesson_can_use_legacy_text(course_dir):
    course = _document(course_dir / "course.json")
    course["levels"] = course["levels"][:1]
    course["levels"][0]["units"] = course["levels"][0]["units"][:1]
    _save(course_dir / "course.json", course)
    unit = _document(_first_unit(course_dir))
    unit["lessons"] = unit["lessons"][:1]
    unit["sentences"] = [s for s in unit["sentences"] if s["lesson_id"] == FIRST]
    _save(_first_unit(course_dir), unit)
    (course_dir / "Trial - 整段连打.txt").write_text("A connected exercise.", encoding="utf-8")
    assert CourseRepository(course_dir.parent).get_lesson(COURSE, FIRST).typing_paragraph == "A connected exercise."


def test_fallback_excludes_review_images_and_unrelated_items(course_dir):
    repo = CourseRepository(course_dir.parent)
    unit = repo.get_unit(COURSE, "ai-l1-u01")
    lesson = unit.lessons[1]
    assert lesson.review_sentence_ids
    owned = [repo.get_sentence(COURSE, key) for key in lesson.new_sentence_ids]
    assert lesson_typing_paragraph(unit, lesson) == " ".join(s.english for s in owned)
    for changed in (
        replace(lesson, lesson_type="assessment"),
        replace(lesson, new_sentence_ids=lesson.new_sentence_ids[:1]),
        replace(lesson, new_sentence_ids=lesson.new_sentence_ids + lesson.review_sentence_ids),
    ):
        assert lesson_typing_paragraph(unit, changed) is None
    for changed in (
        replace(owned[0], status="deprecated"),
        replace(owned[0], english="Not a complete line"),
        replace(owned[0], review_group="unrelated"),
    ):
        assert lesson_typing_paragraph(replace(unit, sentences=(changed, *owned[1:])), lesson) is None
    visual = repo.get_course("global-car-logos").levels[0].units[0]
    assert lesson_typing_paragraph(visual, visual.lessons[0]) is None


def test_paragraph_button_dispatches_exact_lesson_without_changing_progress(tmp_path, course_dir):
    app = QApplication.instance() or QApplication([])
    unit = _document(_first_unit(course_dir))
    unit["lessons"][0]["typing_paragraph"] = "Read the log. Check the last line."
    _save(_first_unit(course_dir), unit)
    ctx = build_app_context(
        data_dir=tmp_path / "data",
        courses_root=course_dir.parent,
        credential_store=MemoryCredentialStore(),
        tts_credential_store=MemoryCredentialStore(),
    )
    page = CoursePage(ctx.course_repository, ctx.course_progress_service)
    try:
        calls = []
        page.paragraph_requested.connect(lambda *args: calls.append(args))
        page.show()
        page.show_lesson(COURSE, FIRST)
        app.processEvents()
        assert page.paragraph_button.isVisible()
        assert page.paragraph_button.text() == "整段跟打"
        QTest.keyClick(page.paragraph_button, Qt.Key.Key_Space)
        assert calls == [(COURSE, FIRST)]
        get_text = ctx.course_learning_service.get_typing_paragraph
        assert get_text(*calls[0]) == unit["lessons"][0]["typing_paragraph"]
        assert get_text(COURSE, "unknown") is None
        assert ctx.course_progress_service.get_enrollment(COURSE) is None
        page.show_lesson(COURSE, "ai-l1-u01-d06")
        assert page.paragraph_button.isHidden()
        page.paragraph_button.click()
        assert calls == [(COURSE, FIRST)]
    finally:
        page.close()
        ctx.database.close()
