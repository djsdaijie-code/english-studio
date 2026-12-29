"""Optional local notebook pages live inside the normal SQLite snapshots."""
from __future__ import annotations

import sqlite3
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


@dataclass(frozen=True)
class DayDraft(Page):
    cursor: int = -1
    scroll: int = -1


class CourseDraftStore:
    """One editable document per stable course and lesson. Leave legacy pages intact."""

    def __init__(self, database: DatabaseManager):
        self.db = database

    def prepare(self):
        conn = self.db.connect()
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='course_drafts'").fetchone():
            return
        old = NotebookStore(self.db)
        has_pages = old._exists() and conn.execute(
            "SELECT 1 FROM study_notebook_pages WHERE book LIKE 'course:%' LIMIT 1"
        ).fetchone()
        if has_pages:
            self.db.backup_to(self.db.db_path.parent / "backups", "before-course-drafts")
        # The table itself marks completion. SQLite rolls back the DDL and the
        # copied records together if any part of the conversion fails.
        with self.db.transaction() as db:
            db.execute("""CREATE TABLE course_drafts (
                id INTEGER PRIMARY KEY, book TEXT NOT NULL, title TEXT NOT NULL,
                lesson TEXT NOT NULL, subtitle TEXT NOT NULL, created TEXT NOT NULL,
                updated TEXT NOT NULL, body TEXT NOT NULL, revision INTEGER NOT NULL,
                cursor INTEGER NOT NULL DEFAULT -1, scroll INTEGER NOT NULL DEFAULT -1,
                UNIQUE(book, lesson)
            )""")
            if has_pages:
                for book in old.books():
                    if not book.startswith("course:"):
                        continue
                    days = {}
                    for page in old.pages(book):
                        days.setdefault(page.topic.lesson, []).append(page)
                    for lesson, pages in days.items():
                        latest = max(pages, key=lambda p: (p.updated, p.id))
                        text = "\n\n────────────\n\n".join(p.text for p in pages if p.text.strip())
                        db.execute("""INSERT INTO course_drafts
                            (book,title,lesson,subtitle,created,updated,body,revision)
                            VALUES (?,?,?,?,?,?,?,1)""",
                            (book, latest.topic.title, lesson, latest.topic.subtitle,
                             pages[0].created, latest.updated, text))

    def books(self):
        return dict(self.db.connect().execute("SELECT book,title FROM course_drafts WHERE trim(body)!='' ORDER BY updated,id"))

    def outline(self, book):
        return dict(self.db.connect().execute(
            "SELECT lesson,subtitle FROM course_drafts WHERE book=? AND trim(body)!='' ORDER BY updated,id",
            (book,),
        ))

    @staticmethod
    def _draft(row):
        return DayDraft(row["id"], Topic(row["book"], row["title"], row["lesson"], row["subtitle"]),
                        row["created"], row["updated"], row["body"], row["revision"], row["cursor"], row["scroll"])

    def day(self, book, lesson):
        row = self.db.connect().execute(
            "SELECT * FROM course_drafts WHERE book=? AND lesson=?", (book, lesson)
        ).fetchone()
        return self._draft(row) if row else None

    def pages(self, book):
        return [self._draft(row) for row in self.db.connect().execute(
            "SELECT * FROM course_drafts WHERE book=? ORDER BY id", (book,)
        )]

    def save(self, topic, draft, text, cursor, scroll):
        now = datetime.now().isoformat(timespec="seconds")
        with self.db.transaction() as db:
            if draft is None:
                db.execute("""INSERT INTO course_drafts
                    (book,title,lesson,subtitle,created,updated,body,revision,cursor,scroll)
                    VALUES (?,?,?,?,?,?,?,1,?,?)""",
                    (topic.book, topic.title, topic.lesson, topic.subtitle, now, now, text, cursor, scroll))
            else:
                result = db.execute("""UPDATE course_drafts
                    SET body=?, updated=?, title=?, subtitle=?, cursor=?, scroll=?, revision=revision+1
                    WHERE id=? AND book=? AND lesson=? AND revision=?""",
                    (text, now, topic.title, topic.subtitle, cursor, scroll, draft.id,
                     topic.book, topic.lesson, draft.revision))
                if not result.rowcount:
                    raise sqlite3.IntegrityError("草稿已在另一窗口修改")
            return self.day(topic.book, topic.lesson)

    def remember(self, draft, cursor, scroll):
        # Moving around a draft must not change its last edit time or revision.
        with self.db.transaction() as db:
            db.execute("""UPDATE course_drafts SET cursor=?, scroll=?
                          WHERE id=? AND book=? AND lesson=? AND revision=?""",
                       (cursor, scroll, draft.id, draft.topic.book, draft.topic.lesson, draft.revision))
