"""Optional local notebook pages live inside the normal SQLite snapshots."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from english_typing_trainer.database.manager import DatabaseManager


@dataclass(frozen=True)
class Topic:
    book: str
    title: str
    lesson: str
    subtitle: str


@dataclass(frozen=True)
class Page:
    id: int
    topic: Topic
    created: str
    updated: str
    text: str
    revision: int


class NotebookStore:
    def __init__(self, database: DatabaseManager):
        self.db = database

    def _exists(self) -> bool:
        return bool(self.db.connect().execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='study_notebook_pages'"
        ).fetchone())

    def books(self) -> dict[str, str]:
        if not self._exists():
            return {}
        return dict(self.db.connect().execute(
            "SELECT book, title FROM study_notebook_pages ORDER BY id"
        ))

    def pages(self, book: str) -> list[Page]:
        if not self._exists():
            return []
        return [
            Page(row["id"], Topic(row["book"], row["title"], row["lesson"], row["subtitle"]),
                 row["created"], row["updated"], row["body"], row["revision"])
            for row in self.db.connect().execute(
                "SELECT * FROM study_notebook_pages WHERE book=? ORDER BY id", (book,)
            )
        ]

    def save(self, topic: Topic, page: Page | None, text: str) -> Page:
        now = datetime.now().isoformat(timespec="seconds")
        with self.db.transaction() as conn:
            if page is not None:
                if page.topic != topic:
                    raise ValueError("草稿归属不一致")
                result = conn.execute(
                    """UPDATE study_notebook_pages SET body=?, updated=?, revision=revision+1
                    WHERE id=? AND book=? AND revision=?""",
                    (text, now, page.id, topic.book, page.revision),
                )
                if result.rowcount:
                    return Page(page.id, topic, page.created, now, text, page.revision + 1)
                # Another window has edited this page. Preserve both versions.
            conn.execute("""CREATE TABLE IF NOT EXISTS study_notebook_pages (
                id INTEGER PRIMARY KEY, book TEXT NOT NULL, title TEXT NOT NULL,
                lesson TEXT NOT NULL, subtitle TEXT NOT NULL, created TEXT NOT NULL,
                updated TEXT NOT NULL, body TEXT NOT NULL, revision INTEGER NOT NULL
            )""")
            result = conn.execute(
                """INSERT INTO study_notebook_pages
                   (book,title,lesson,subtitle,created,updated,body,revision)
                   VALUES (?,?,?,?,?,?,?,1)""",
                (topic.book, topic.title, topic.lesson, topic.subtitle, now, now, text),
            )
            return Page(result.lastrowid, topic, now, now, text, 1)
