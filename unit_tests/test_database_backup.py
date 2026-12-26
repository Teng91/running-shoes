import os
import sqlite3
import subprocess
import sys
import time
from contextlib import closing

import pytest
from sqlalchemy import create_engine

from backend.database import Base
from scripts.database_backup import (
    STALE_TMP_AGE_SECONDS,
    create_backup,
    drill_backup,
    restore_backup,
    verify_backup,
)


def make_database(path, username="Demo", *, journal_mode=None):
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        if journal_mode is not None:
            connection.exec_driver_sql(f"PRAGMA journal_mode={journal_mode}")
        connection.exec_driver_sql(
            "INSERT INTO users (username, hashed_password, token_version, created_at) "
            "VALUES (?, ?, 0, CURRENT_TIMESTAMP)",
            (username, "not-a-real-hash"),
        )
    engine.dispose()


def usernames(path):
    connection = sqlite3.connect(path)
    try:
        return [row[0] for row in connection.execute("SELECT username FROM users")]
    finally:
        connection.close()


def test_create_and_verify_backup_with_checksum(tmp_path):
    source = tmp_path / "source.db"
    make_database(source)
    backup = create_backup(source, tmp_path / "backups", keep=2)

    metadata = verify_backup(backup)

    assert metadata["sha256"]
    assert backup.with_suffix(".db.sha256").is_file()
    assert usernames(backup) == ["Demo"]


def test_backup_retention_removes_only_old_managed_snapshots(tmp_path):
    source = tmp_path / "source.db"
    make_database(source)
    backup_dir = tmp_path / "backups"
    create_backup(source, backup_dir, keep=1)
    newest = create_backup(source, backup_dir, keep=1)

    assert list(backup_dir.glob("shoes-*.db")) == [newest]
    assert source.exists()


def test_backup_retention_keeps_newest_when_snapshots_share_an_mtime(tmp_path, monkeypatch):
    """Back-to-back snapshots in one filesystem clock tick must still keep the newest."""
    from scripts import database_backup

    source = tmp_path / "source.db"
    make_database(source)
    stamps = iter(f"20261109T1000000000{index:02d}Z" for index in range(1, 4))
    monkeypatch.setattr(database_backup, "_timestamp", lambda: next(stamps))
    snapshot = database_backup._sqlite_snapshot

    def snapshot_in_same_tick(source_path, destination):
        snapshot(source_path, destination)
        os.utime(destination, ns=(1_000_000_000, 1_000_000_000))

    monkeypatch.setattr(database_backup, "_sqlite_snapshot", snapshot_in_same_tick)
    backup_dir = tmp_path / "backups"
    oldest = create_backup(source, backup_dir, keep=3)
    middle = create_backup(source, backup_dir, keep=3)
    newest = create_backup(source, backup_dir, keep=2)

    assert sorted(backup_dir.glob("shoes-*.db")) == [middle, newest]
    assert not oldest.with_suffix(".db.sha256").exists()


def test_restore_requires_confirmation_and_preserves_previous_database(tmp_path):
    source = tmp_path / "source.db"
    destination = tmp_path / "destination.db"
    make_database(source, "BackupUser")
    make_database(destination, "CurrentUser")
    backup = create_backup(source, tmp_path / "backups")

    with pytest.raises(ValueError, match="RESTORE"):
        restore_backup(backup, destination, confirmation="no")

    safety = restore_backup(backup, destination, confirmation="RESTORE")

    assert usernames(destination) == ["BackupUser"]
    assert safety is not None
    assert usernames(safety) == ["CurrentUser"]


def test_verify_rejects_a_corrupt_database(tmp_path):
    broken = tmp_path / "broken.db"
    broken.write_bytes(b"not sqlite")

    with pytest.raises((ValueError, sqlite3.DatabaseError)):
        verify_backup(broken)


def test_restore_recovers_crashed_wal_without_replaying_old_data(tmp_path):
    source, destination = tmp_path / "source.db", tmp_path / "destination.db"
    make_database(source, "BackupUser")
    make_database(destination, "CurrentUser")
    backup = create_backup(source, tmp_path / "backups")
    subprocess.run(
        [sys.executable, "-c", """
import os, sqlite3, sys
connection = sqlite3.connect(sys.argv[1])
connection.execute('PRAGMA journal_mode=WAL')
connection.execute("UPDATE users SET username='CommittedBeforeCrash'")
connection.commit()
os._exit(0)
""", str(destination)],
        check=True,
    )
    assert destination.with_name(destination.name + "-wal").exists()

    safety = restore_backup(backup, destination, confirmation="RESTORE")

    assert usernames(destination) == ["BackupUser"]
    assert usernames(destination) == ["BackupUser"]  # Reopen must not replay old WAL.
    assert safety is not None
    assert usernames(safety) == ["CommittedBeforeCrash"]


@pytest.mark.parametrize("journal_mode", ["WAL", "DELETE"])
def test_restore_refuses_busy_database_and_preserves_data(tmp_path, journal_mode):
    source, destination = tmp_path / "source.db", tmp_path / "destination.db"
    make_database(source, "BackupUser")
    make_database(destination, "CurrentUser")
    backup = create_backup(source, tmp_path / "backups")
    active = sqlite3.connect(destination)
    try:
        active.execute(f"PRAGMA journal_mode={journal_mode}")
        active.execute("BEGIN IMMEDIATE")
        active.execute("UPDATE users SET username='Uncommitted'")
        with pytest.raises(ValueError, match=r"busy.*stop all"):
            restore_backup(backup, destination, confirmation="RESTORE")
        assert active.execute("SELECT username FROM users").fetchone()[0] == "Uncommitted"
        active.rollback()
    finally:
        active.close()
    assert usernames(destination) == ["CurrentUser"]


def test_restore_new_destination_and_reject_same_source(tmp_path):
    source, destination = tmp_path / "source.db", tmp_path / "new.db"
    make_database(source, "BackupUser")
    backup = create_backup(source, tmp_path / "backups")
    assert restore_backup(backup, destination, confirmation="RESTORE") is None
    assert usernames(destination) == ["BackupUser"]
    with pytest.raises(ValueError, match="different files"):
        restore_backup(backup, backup, confirmation="RESTORE")



def _restore_over(tmp_path, prepare):
    source, destination = tmp_path / "source.db", tmp_path / "destination.db"
    make_database(source, "BackupUser")
    backup = create_backup(source, tmp_path / "backups")
    prepare(destination)
    safety = restore_backup(backup, destination, confirmation="RESTORE")
    assert usernames(destination) == ["BackupUser"]
    verify_backup(destination, check_checksum=False)
    assert safety is not None and safety.is_file()
    assert sorted(tmp_path.glob("destination.pre-restore-*.db")) == [safety]
    return safety


def test_restore_replaces_an_empty_destination_file(tmp_path):
    safety = _restore_over(tmp_path, lambda path: path.write_bytes(b""))
    with closing(sqlite3.connect(safety)) as connection:
        assert connection.execute("SELECT count(*) FROM sqlite_master").fetchone() == (0,)


def test_restore_replaces_a_destination_missing_tables(tmp_path):
    def drop_runs(path):
        make_database(path, "CurrentUser")
        with closing(sqlite3.connect(path)) as connection:
            connection.execute("DROP TABLE runs")
            connection.commit()

    safety = _restore_over(tmp_path, drop_runs)
    assert usernames(safety) == ["CurrentUser"]


def test_restore_moves_aside_a_destination_that_is_not_sqlite(tmp_path):
    def corrupt(path):
        path.write_bytes(b"not a sqlite database" * 100)
        path.with_name(path.name + "-wal").write_bytes(b"stale wal")

    safety = _restore_over(tmp_path, corrupt)
    assert safety.read_bytes() == b"not a sqlite database" * 100
    assert safety.with_name(safety.name + "-wal").read_bytes() == b"stale wal"
    assert not (tmp_path / "destination.db-wal").exists()


def test_failed_backup_leaves_no_snapshot_and_keeps_valid_backups(tmp_path):
    source, backup_dir = tmp_path / "source.db", tmp_path / "backups"
    make_database(source)
    first = create_backup(source, backup_dir, keep=2)
    second = create_backup(source, backup_dir, keep=2)
    broken = tmp_path / "broken.db"
    with closing(sqlite3.connect(broken)) as connection:
        connection.execute("CREATE TABLE unrelated (id INTEGER)")
        connection.commit()

    with pytest.raises(ValueError, match="missing required tables"):
        create_backup(broken, backup_dir, keep=2)

    assert sorted(path.name for path in backup_dir.iterdir()) == sorted(
        [first.name, f"{first.name}.sha256", second.name, f"{second.name}.sha256"]
    )
    third = create_backup(source, backup_dir, keep=2)
    assert sorted(backup_dir.glob("shoes-*.db")) == [second, third]


@pytest.mark.parametrize("content", ["", "   \n", "not-a-digest  shoes.db\n"])
def test_verify_rejects_an_empty_or_malformed_checksum_file(tmp_path, content):
    source = tmp_path / "source.db"
    make_database(source)
    backup = create_backup(source, tmp_path / "backups")
    backup.with_suffix(".db.sha256").write_text(content, encoding="ascii")

    with pytest.raises(ValueError, match="checksum file is empty or malformed"):
        verify_backup(backup)


def test_wal_source_backup_verify_and_drill_leave_no_sidecars(tmp_path):
    source, backup_dir = tmp_path / "source.db", tmp_path / "backups"
    make_database(source, "WalUser", journal_mode="WAL")
    # Keep a WAL writer open with an uncheckpointed commit to match production.
    writer = sqlite3.connect(source)
    try:
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute(
            "INSERT INTO users (username, hashed_password, token_version, created_at) "
            "VALUES ('WalPending', 'not-a-real-hash', 0, CURRENT_TIMESTAMP)"
        )
        writer.commit()

        create_backup(source, backup_dir, keep=2)
        second = create_backup(source, backup_dir, keep=2)
        third = create_backup(source, backup_dir, keep=2)
    finally:
        writer.close()

    with closing(sqlite3.connect(f"file:{third}?mode=ro", uri=True)) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("delete",)
    assert sorted(usernames(third)) == ["WalPending", "WalUser"]
    assert verify_backup(third)["sha256"]
    assert drill_backup(third)["restore_drill"] == "passed"
    assert sorted(path.name for path in backup_dir.iterdir()) == sorted(
        [second.name, f"{second.name}.sha256", third.name, f"{third.name}.sha256"]
    )


def test_failed_wal_backup_leaves_no_temp_or_sidecar_files(tmp_path, monkeypatch):
    from scripts import database_backup

    source, backup_dir = tmp_path / "source.db", tmp_path / "backups"
    make_database(source, journal_mode="WAL")
    existing = create_backup(source, backup_dir, keep=2)

    broken = tmp_path / "broken.db"
    with closing(sqlite3.connect(broken)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE unrelated (id INTEGER)")
        connection.commit()

    with pytest.raises(ValueError, match="missing required tables"):
        create_backup(broken, backup_dir, keep=2)

    assert sorted(path.name for path in backup_dir.iterdir()) == sorted(
        [existing.name, f"{existing.name}.sha256"]
    )

    # Even if a failure occurs while temp sidecars exist, cleanup removes them too.
    real_snapshot = database_backup._sqlite_snapshot

    def snapshot_then_leave_sidecars(src, dst):
        real_snapshot(src, dst)
        dst.with_name(dst.name + "-wal").write_bytes(b"")
        dst.with_name(dst.name + "-shm").write_bytes(b"stale")
        raise RuntimeError("interrupted after snapshot")

    monkeypatch.setattr(database_backup, "_sqlite_snapshot", snapshot_then_leave_sidecars)
    with pytest.raises(RuntimeError, match="interrupted after snapshot"):
        create_backup(source, backup_dir, keep=2)

    assert sorted(path.name for path in backup_dir.iterdir()) == sorted(
        [existing.name, f"{existing.name}.sha256"]
    )


def test_backup_retention_removes_expired_sidecars_and_stale_temps(tmp_path):
    source, backup_dir = tmp_path / "source.db", tmp_path / "backups"
    make_database(source, journal_mode="WAL")
    oldest = create_backup(source, backup_dir, keep=2)
    for suffix in ("-wal", "-shm", "-journal"):
        oldest.with_name(oldest.name + suffix).write_bytes(b"legacy-sidecar")

    stale_time = time.time() - STALE_TMP_AGE_SECONDS - 60
    stale_files = [
        backup_dir / ".tmp-shoes-20260101T000000000000Z.db",
        backup_dir / ".tmp-shoes-20260101T000000000000Z.db-shm",
        backup_dir / ".tmp-shoes-20260101T000000000000Z.db-wal",
    ]
    for path in stale_files:
        path.write_bytes(b"leftover")
        os.utime(path, (stale_time, stale_time))

    active_files = [
        backup_dir / ".tmp-shoes-active.db",
        backup_dir / ".tmp-shoes-active.db-shm",
        backup_dir / ".tmp-shoes-active.db-wal",
    ]
    for path in active_files:
        path.write_bytes(b"in-progress")

    second = create_backup(source, backup_dir, keep=2)
    third = create_backup(source, backup_dir, keep=2)

    assert sorted(path.name for path in backup_dir.iterdir()) == sorted(
        [
            second.name,
            f"{second.name}.sha256",
            third.name,
            f"{third.name}.sha256",
            *(path.name for path in active_files),
        ]
    )
