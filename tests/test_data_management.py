from __future__ import annotations

import sqlite3
import zipfile
from contextlib import closing
from datetime import datetime

import pytest

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.database.manager import DatabaseManager
from english_typing_trainer.database.migrations import LATEST_SCHEMA_VERSION, MigrationRunner
from english_typing_trainer.services.data_management import DataManagementService


def test_backup_is_consistent_sqlite_snapshot(tmp_path) -> None:
    context = build_app_context(data_dir=tmp_path / "data")
    try:
        service = DataManagementService(context.database, context.paths.backups_dir, context.paths.logs_dir)
        backup = service.backup_database()
        assert backup.parent == context.paths.backups_dir
        assert service.validate_backup(backup) == 13
        with closing(sqlite3.connect(backup)) as snapshot:
            assert snapshot.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        context.database.close()


def test_restore_rejects_non_database_without_overwriting_user_data(tmp_path) -> None:
    context = build_app_context(data_dir=tmp_path / "data")
    try:
        service = DataManagementService(context.database, context.paths.backups_dir, context.paths.logs_dir)
        invalid = tmp_path / "not-a-backup.db"
        invalid.write_text("not sqlite", encoding="utf-8")
        with pytest.raises(ValueError):
            service.restore_database(invalid)
        assert context.database.get_schema_version() == 13
    finally:
        context.database.close()


def test_diagnostics_export_excludes_database_and_credentials(tmp_path) -> None:
    context = build_app_context(data_dir=tmp_path / "data")
    try:
        (context.paths.logs_dir / "app.log").write_text("safe diagnostic", encoding="utf-8")
        service = DataManagementService(context.database, context.paths.backups_dir, context.paths.logs_dir)
        archive = service.export_diagnostics(tmp_path / "exports")
        with zipfile.ZipFile(archive) as bundle:
            assert "diagnostics.json" in bundle.namelist()
            assert "logs/app.log" in bundle.namelist()
            assert not any(name.endswith(".db") for name in bundle.namelist())
    finally:
        context.database.close()


@pytest.fixture
def database_and_service(tmp_path):
    database = DatabaseManager(tmp_path / "data.db")
    database.initialize()
    try:
        with database.transaction() as connection:
            connection.execute("INSERT INTO settings VALUES ('marker', 'live', '2026-01-01')")
        yield database, DataManagementService(database, tmp_path / "backups", tmp_path / "logs")
    finally:
        database.close()


def _marker(connection):
    return connection.execute("SELECT value FROM settings WHERE key = 'marker'").fetchone()[0]


def test_same_second_backup_and_restore_keep_distinct_snapshots(database_and_service, monkeypatch):
    class FrozenClock(datetime):
        @classmethod
        def now(cls):
            return cls(2026, 1, 1)

    monkeypatch.setattr("english_typing_trainer.services.data_management.datetime", FrozenClock)
    monkeypatch.setattr("english_typing_trainer.database.manager.datetime", FrozenClock)
    database, service = database_and_service
    original = service.backup_database()
    original_bytes = original.read_bytes()
    with database.transaction() as connection:
        connection.execute("UPDATE settings SET value = 'changed' WHERE key = 'marker'")
    safety = service.restore_database(original)

    assert original != safety
    assert original.read_bytes() == original_bytes
    with closing(sqlite3.connect(safety)) as snapshot:
        assert _marker(snapshot) == "changed"
    assert _marker(database.connect()) == "live"
    assert database.get_foreign_keys_enabled()
    assert database.connect().execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    database.close()
    database.initialize()
    assert _marker(database.connect()) == "live"


@pytest.mark.parametrize("damage", [
    "DELETE FROM schema_version",
    "UPDATE schema_version SET version = 0",
    "UPDATE schema_version SET version = 999",
    "DROP TABLE course_review_logs",
    "ALTER TABLE settings RENAME COLUMN value TO wrong_column",
    "INSERT INTO article_progress(article_id, updated_at) VALUES (999, '2026-01-01')",
])
def test_invalid_snapshot_never_replaces_live_data(database_and_service, tmp_path, damage):
    database, service = database_and_service
    invalid = service.backup_database(tmp_path / "external")
    with closing(sqlite3.connect(invalid)) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("UPDATE settings SET value = 'invalid' WHERE key = 'marker'")
        connection.execute(damage)
        connection.commit()
    with pytest.raises(ValueError):
        service.validate_backup(invalid)
    with pytest.raises(ValueError):
        service.restore_database(invalid)
    assert _marker(database.connect()) == "live"
    assert not list((tmp_path / "backups").glob("*.db"))


def _make_legacy_snapshot(path):
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE schema_version(version INTEGER NOT NULL)")
        MigrationRunner()._apply_version_1(connection)
        connection.execute("INSERT INTO settings VALUES ('marker', 'legacy', '2026-01-01')")
        connection.commit()


def test_legacy_backup_is_migrated_on_private_copy(database_and_service, tmp_path):
    database, service = database_and_service
    legacy = tmp_path / "旧版 #1.db"
    _make_legacy_snapshot(legacy)
    original_bytes = legacy.read_bytes()
    assert service.validate_backup(legacy) == 1
    safety = service.restore_database(legacy)
    assert legacy.read_bytes() == original_bytes
    assert database.get_schema_version() == LATEST_SCHEMA_VERSION
    assert _marker(database.connect()) == "legacy"
    with closing(sqlite3.connect(safety)) as snapshot:
        assert _marker(snapshot) == "live"


def test_restore_includes_committed_changes_still_in_wal(database_and_service, tmp_path):
    database, service = database_and_service
    backup = service.backup_database(tmp_path / "external")
    with closing(sqlite3.connect(backup)) as source:
        source.execute("PRAGMA journal_mode = WAL")
        source.execute("PRAGMA wal_autocheckpoint = 0")
        source.execute("UPDATE settings SET value = 'from-wal' WHERE key = 'marker'")
        source.commit()
        assert backup.with_suffix(".db-wal").stat().st_size > 0
        service.restore_database(backup)
        assert _marker(database.connect()) == "from-wal"


def test_failed_migration_preserves_live_connection_and_data(database_and_service, tmp_path, monkeypatch):
    database, service = database_and_service
    legacy = tmp_path / "legacy.db"
    _make_legacy_snapshot(legacy)
    original_bytes = legacy.read_bytes()
    live = database.connect()

    def fail_migration(self, connection):
        raise RuntimeError("simulated migration failure")

    monkeypatch.setattr(MigrationRunner, "_apply_version_3", fail_migration)
    with pytest.raises(RuntimeError, match="simulated migration failure"):
        service.restore_database(legacy)
    assert _marker(live) == "live"
    assert database.get_schema_version() == LATEST_SCHEMA_VERSION
    assert legacy.read_bytes() == original_bytes
    assert not list((tmp_path / "backups").glob("*.db"))


def test_backup_rejects_active_transaction_and_cleans_up_failed_snapshot(
    database_and_service, tmp_path, monkeypatch
):
    database, service = database_and_service
    with database.transaction():
        with pytest.raises(RuntimeError, match="事务"):
            service.backup_database()

    def fail_copy(source, target):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr("english_typing_trainer.database.manager.copy_snapshot", fail_copy)
    with pytest.raises(sqlite3.OperationalError, match="disk full"):
        service.backup_database()
    assert not list((tmp_path / "backups").glob("*.db"))
    assert _marker(database.connect()) == "live"


def test_restore_rejects_live_file_and_busy_destination(database_and_service, tmp_path):
    database, service = database_and_service
    with pytest.raises(ValueError, match="当前使用"):
        service.restore_database(database.db_path)
    legacy = tmp_path / "legacy.db"
    _make_legacy_snapshot(legacy)
    database.connect().execute("PRAGMA busy_timeout = 1")
    with database.independent_transaction() as writer:
        writer.execute("UPDATE settings SET value = 'changed' WHERE key = 'marker'")
        with pytest.raises(RuntimeError, match="使用中"):
            service.restore_database(legacy)
    assert _marker(database.connect()) == "changed"
