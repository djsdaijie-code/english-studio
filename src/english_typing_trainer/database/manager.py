from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Iterator

from english_typing_trainer.database.migrations import LATEST_SCHEMA_VERSION, MigrationRunner


def copy_snapshot(source: sqlite3.Connection, target: sqlite3.Connection) -> None:
    # The backup API retries BUSY/LOCKED forever, even on the caller's own
    # write lock. Return control to the UI once SQLite's busy timeout expires.
    def check_lock(status: int, _remaining: int, _total: int) -> None:
        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise RuntimeError("数据库正在使用中，请稍后重试。")

    source.backup(target, progress=check_lock)


class DatabaseManager:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._connection: sqlite3.Connection | None = None
        self._migrations = MigrationRunner()

    def initialize(self) -> None:
        connection = self.connect()
        current_version = self._current_version(connection)
        if 0 < current_version < LATEST_SCHEMA_VERSION:
            self.backup_to(
                self.db_path.parent / "backups",
                f"typing_trainer-v{current_version}-before-v{LATEST_SCHEMA_VERSION}",
            )
        self._migrations.migrate(connection)
        connection.commit()

    def connect(self) -> sqlite3.Connection:
        if self._connection is None:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self.db_path)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
            self._connection = connection
        return self._connection

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            connection.execute("BEGIN")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise

    @contextmanager
    def independent_connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def independent_transaction(self) -> Iterator[sqlite3.Connection]:
        with self.independent_connection() as connection:
            try:
                connection.execute("BEGIN")
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def get_schema_version(self) -> int:
        return self._current_version(self.connect())

    def get_foreign_keys_enabled(self) -> bool:
        row = self.connect().execute("PRAGMA foreign_keys").fetchone()
        return bool(row[0]) if row else False

    @property
    def latest_schema_version(self) -> int:
        return LATEST_SCHEMA_VERSION

    def _current_version(self, connection: sqlite3.Connection) -> int:
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_version'"
        ).fetchone()
        if table is None:
            return 0
        row = connection.execute(
            "SELECT version FROM schema_version ORDER BY version DESC LIMIT 1"
        ).fetchone()
        return int(row[0]) if row else 0

    def backup_to(self, directory: Path, prefix: str) -> Path:
        connection = self.connect()
        if connection.in_transaction:
            raise RuntimeError("请等待当前数据库事务完成后再备份。")
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        with NamedTemporaryFile(
            dir=directory, prefix=f"{prefix}-{stamp}-", suffix=".db", delete=False
        ) as file:
            backup_path = Path(file.name)
        try:
            with closing(sqlite3.connect(backup_path)) as target:
                copy_snapshot(connection, target)
                # A standalone backup must also open from a read-only directory.
                target.execute("PRAGMA journal_mode = DELETE")
        except Exception:
            backup_path.unlink(missing_ok=True)
            raise
        return backup_path
