"""A single article can have both a reading bookmark and a typing cursor."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from english_typing_trainer.database.repositories import ArticleRepository
from english_typing_trainer.models.article import Article
from english_typing_trainer.typing_engine.language import is_chinese_typing_text


@dataclass(frozen=True)
class Progress:
    mode: str
    position: int = 0
    total: int = 0
    stamp: datetime | None = None
    done: bool = False


@dataclass(frozen=True)
class Entry:
    article: Article
    typing: Progress
    reading: Progress | None
    latest: str

    def progress(self, mode: str = "all") -> Progress:
        if (self.latest if mode == "all" else mode) == "reading" and self.reading:
            return self.reading
        return self.typing


@dataclass(frozen=True)
class Excerpt:
    previous: str
    current: str
    following: str
    translation: str
    count: int


def _local(stamp):
    return stamp.astimezone().replace(tzinfo=None) if stamp and stamp.tzinfo else stamp


class ArticleShelf:
    def __init__(self, context, reading):
        self.context = context
        self.reading = reading
        self.repo = ArticleRepository(context.database.connect)

    def entries(self, articles: list[Article]) -> dict[int, Entry]:
        positions = {r["id"]: r["position"] for r in self.repo.recent_typing_progress()}
        bookmarks = {key: (_local(date), data) for key, _, date, data in self.reading.recent_bookmarks()}
        result = {}
        for article in articles:
            key = article.id
            chinese = is_chinese_typing_text(article.full_text)
            size = len(article.full_text)
            offset = min(size, max(0, positions.get(key, article.current_character_index)))
            done = (article.section_count > 0 and article.completed_section_count >= article.section_count) or offset >= size
            typing = Progress("chinese" if chinese else "typing", size if done else offset,
                              size, _local(article.last_practiced_at), done)
            latest = typing.mode
            reading = None
            pasted = article.original_filename == "粘贴导入（英文精读）"
            if not chinese or key in bookmarks or pasted:
                stamp, saved = bookmarks.get(key, (None, {}))
                total = saved.get("total", 0)
                finished = saved.get("completed", False)
                reading = Progress("reading", total if finished else saved.get("index", 0), total, stamp, finished)
                if (stamp and (not typing.stamp or stamp >= typing.stamp)) or (not typing.stamp and pasted):
                    latest = "reading"
            result[key] = Entry(article, typing, reading, latest)
        return result

    def excerpt(self, entry: Entry, mode: str) -> Excerpt:
        """Look up context locally. Browsing must not move a bookmark or translate."""
        progress = entry.progress(mode)
        if mode == "chinese":
            text = entry.article.full_text
            spans = list(re.finditer(r"[^。！？\n]{0,64}[。！？\n]|[^。！？\n]{1,64}", text))
            index = next((i for i, m in enumerate(spans) if m.end() > progress.position), len(spans)-1)
            def part(i):
                return spans[i].group().strip() if 0 <= i < len(spans) else ""
            return Excerpt(part(index-1), part(index), part(index+1), "", len(text))

        sentences = [
            sentence for section in self.context.article_library.get_sections(entry.article.id)
            for sentence in self.context.sentence_service.preview_for_section(section.id)
        ]
        if not sentences:
            return Excerpt("", entry.article.full_text[:300], "", "", 0)
        if mode == "reading":
            index = min(progress.position, len(sentences)-1)
        else:
            index = next((i for i, s in enumerate(sentences) if s.end_offset > progress.position), len(sentences)-1)
        current = sentences[index]
        cached = self.context.translation_service.get(current.sentence_hash)
        translation = cached.chinese_translation if cached and (cached.is_user_edited or cached.status == "completed") else ""
        return Excerpt(
            sentences[index-1].normalized_text if index else "", current.normalized_text,
            sentences[index+1].normalized_text if index+1 < len(sentences) else "", translation, len(sentences),
        )
