from __future__ import annotations

import logging
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from english_typing_trainer.database.repositories import ArticleRepository
from english_typing_trainer.services.reading_service import ReadingService

if TYPE_CHECKING:
    from english_typing_trainer.application.context import AppContext


@dataclass(frozen=True, slots=True)
class LearningTarget:
    kind: Literal["course", "reading", "typing"]
    title: str
    location: str
    detail: str
    progress: int
    studied_at: datetime | None
    article_id: int | None = None
    course_id: str | None = None
    lesson_id: str | None = None

    @property
    def resumable(self) -> bool:
        return self.lesson_id is not None if self.kind == "course" else self.progress < 100

    @property
    def label(self) -> str:
        return {"course": "系统课程", "typing": "文章打字", "reading": "英文精读"}[self.kind]

    @property
    def action(self) -> str:
        if self.kind == "course":
            if not self.lesson_id:
                return "查看课程"
            return "继续课程" if self.studied_at else "开始课程"
        if self.kind == "reading":
            return "继续精读" if self.resumable else "重新精读"
        return "继续打字" if self.resumable else "再练一次"


def _local(stamp: datetime) -> datetime:
    return stamp.astimezone().replace(tzinfo=None) if stamp.tzinfo else stamp


def _recent_and_unfinished(targets: Iterable[LearningTarget]) -> Iterator[LearningTarget]:
    """Inputs are newest first. Keep an older unfinished item even after three completions."""
    found = False
    for index, target in enumerate(targets):
        if index < 3 or target.resumable:
            yield target
        found |= target.resumable
        if index >= 2 and found:
            break


class HomeLearningService:
    def __init__(self, context: AppContext, reading: ReadingService) -> None:
        self.context = context
        self.articles = ArticleRepository(context.database.connect)
        self.reading = reading

    def _typing_targets(self) -> Iterator[LearningTarget]:
        for row in self.articles.recent_typing_progress():
            total = row["character_count"]
            done = row["completed_section_count"] >= row["section_count"] or row["position"] >= total
            position = total if done else max(0, row["position"])
            try:
                stamp = _local(datetime.fromisoformat(row["last_practiced_at"]))
            except (ValueError, TypeError):
                continue
            yield LearningTarget(
                "typing", row["title"], f"第 {row['current_section_index'] + 1} / {row['section_count']} 段",
                f"已输入 {position:,} / {total:,} 个字符",
                100 if done else min(99, position * 100 // total),
                stamp, article_id=row["id"],
            )

    def _reading_targets(self) -> Iterator[LearningTarget]:
        for article_id, title, stamp, bookmark in self.reading.recent_bookmarks():
            index, total = bookmark["index"], bookmark["total"]
            yield LearningTarget(
                "reading", title, f"第 {index + 1} / {total} 句",
                "全文已读完" if bookmark["completed"] else f"还有 {total - index} 句未读",
                100 if bookmark["completed"] else index * 100 // total,
                _local(stamp), article_id=article_id,
            )

    def _course_targets(self) -> Iterator[LearningTarget]:
        service = self.context.course_progress_service
        suggested = False
        for course in self.context.course_repository.list_courses():
            enrollment = service.get_enrollment(course.course_id)
            if enrollment and enrollment.status in {"paused", "archived"}:
                continue
            if not enrollment and suggested:
                continue
            lesson = service.get_next_lesson(course.course_id)
            summary = service.get_course_progress(course.course_id)
            studied_at = None
            if enrollment:
                studied_at = _local(enrollment.last_studied_at or enrollment.enrolled_at)
            elif lesson:
                suggested = True
            else:
                continue
            remaining = summary.total_required_items - summary.completed_required_items
            yield LearningTarget(
                "course", course.title,
                f"Day {course.lesson_days[lesson.lesson_id]}  ·  {lesson.title}" if lesson else "可自由选择课程复习",
                f"剩余 {remaining} 项必修内容" if remaining else "必修内容已完成",
                100 if summary.is_completed else min(99, round(summary.completion_percentage)),
                studied_at, course_id=course.course_id, lesson_id=lesson.lesson_id if lesson else None,
            )

    def targets(self) -> tuple[LearningTarget | None, LearningTarget | None, list[LearningTarget]]:
        items = []
        sources = {
            "typing": _recent_and_unfinished(self._typing_targets()),
            "reading": _recent_and_unfinished(self._reading_targets()),
            "courses": self._course_targets(),
        }
        for name, source in sources.items():
            try:
                items.extend(source)
            except Exception:
                logging.getLogger(__name__).exception("Unable to load home progress for %s", name)
        items.sort(key=lambda item: item.studied_at or datetime.min, reverse=True)
        primary = next((item for item in items if item.resumable), None)
        course = next((item for item in items if item.kind == "course" and item.resumable), None)
        recent = [item for item in items if item.studied_at][:3]
        return primary, course, recent
