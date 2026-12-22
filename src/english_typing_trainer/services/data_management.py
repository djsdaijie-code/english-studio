from __future__ import annotations

import json
import sqlite3
import zipfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

from english_typing_trainer import __version__
from english_typing_trainer.branding import APP_NAME
from english_typing_trainer.database.manager import DatabaseManager, copy_snapshot
from english_typing_trainer.database.migrations import LATEST_SCHEMA_VERSION, MigrationRunner


class DataManagementService:
    """Explicit, local-only maintenance actions for a user's app data."""

    def __init__(self, database: DatabaseManager, backups_dir: Path, logs_dir: Path) -> None:
        self._database = database
        self._backups_dir = backups_dir
        self._logs_dir = logs_dir

    def backup_database(self, destination_dir: Path | None = None) -> Path:
        return self._database.backup_to(destination_dir or self._backups_dir, "EnglishStudio-backup")

    def validate_backup(self, backup_path: Path) -> int:
        with closing(sqlite3.connect("")) as candidate:
            return self._prepare_backup(backup_path, candidate)

    def restore_database(self, backup_path: Path) -> Path:
        # An empty SQLite filename gives a private temporary database, deleted on close.
        with closing(sqlite3.connect("")) as candidate:
            self._prepare_backup(backup_path, candidate)
            safety_backup = self.backup_database()
            # SQLite commits the validated snapshot as a single write transaction.
            copy_snapshot(candidate, self._database.connect())
            return safety_backup

    def _prepare_backup(self, backup_path: Path, candidate: sqlite3.Connection) -> int:
        if not backup_path.is_file():
            raise ValueError("请选择有效的 SQLite 数据库备份文件。")
        if self._database.db_path.exists() and backup_path.samefile(self._database.db_path):
            raise ValueError("请选择备份文件，不能从当前使用的数据库恢复。")

        try:
            uri = f"{backup_path.resolve().as_uri()}?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as source:
                copy_snapshot(source, candidate)

            versions = candidate.execute("SELECT version FROM schema_version LIMIT 2").fetchall()
            if len(versions) != 1 or not isinstance(versions[0][0], int) or versions[0][0] < 1:
                raise ValueError(f"所选文件不是{APP_NAME}数据库备份。")
            version = versions[0][0]
            if version > LATEST_SCHEMA_VERSION:
                raise ValueError("备份的数据库版本比当前程序新，无法安全恢复。")

            candidate.execute("PRAGMA foreign_keys = ON")
            if version < LATEST_SCHEMA_VERSION:
                MigrationRunner().migrate(candidate)
            if candidate.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("所选备份未通过 SQLite 完整性检查。")
            if candidate.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ValueError("所选备份存在失效的数据关联，无法安全恢复。")
            # Derive required tables and columns from the current migrations. A
            # schema_version row alone does not establish a usable app database.
            with closing(sqlite3.connect(":memory:")) as reference:
                MigrationRunner().migrate(reference)
                if not self._columns(reference) <= self._columns(candidate):
                    raise ValueError(f"所选备份缺少{APP_NAME}所需的数据表或字段。")
            return version
        except sqlite3.DatabaseError as exc:
            raise ValueError(f"所选文件不是有效的{APP_NAME}数据库备份，或无法完成升级。") from exc

    @staticmethod
    def _columns(connection: sqlite3.Connection) -> set[tuple[str, str]]:
        return set(connection.execute(
            """
            SELECT m.name, c.name
            FROM sqlite_master AS m, pragma_table_info(m.name) AS c
            WHERE m.type = 'table' AND m.name NOT LIKE 'sqlite_%'
            """
        ))

    def export_diagnostics(self, destination_dir: Path) -> Path:
        destination_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        archive = destination_dir / f"EnglishStudio-diagnostics-{stamp}.zip"
        diagnostics = {
            "application": "English Studio",
            "version": __version__,
            "schema_version": self._database.get_schema_version(),
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("diagnostics.json", json.dumps(diagnostics, ensure_ascii=False, indent=2))
            for log_path in sorted(self._logs_dir.glob("*.log")):
                bundle.write(log_path, f"logs/{log_path.name}")
        return archive
