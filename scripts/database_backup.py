"""Create, verify, retain, and safely restore Running Shoes SQLite backups."""

import argparse
import hashlib
import re
import sqlite3
import stat
import tempfile
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

REQUIRED_TABLES = {"users", "shoes", "runs", "monthly_mileages"}
_SHA256_HEX = re.compile(r"[0-9a-f]{64}")
_SQLITE_SIDECARS = ("-wal", "-shm", "-journal")
_SQLITE_HEADER = b"SQLite format 3\x00"
STALE_TMP_AGE_SECONDS = 24 * 60 * 60


def _timestamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_backup(path: Path, *, check_checksum: bool = True) -> dict[str, object]:
    path = path.resolve()
    if not path.is_file():
        raise ValueError(f"backup does not exist: {path}")
    checksum_path = path.with_suffix(path.suffix + ".sha256")
    digest = _sha256(path)
    if check_checksum and checksum_path.exists():
        fields = checksum_path.read_text(encoding="ascii", errors="replace").split()
        expected = fields[0].lower() if fields else ""
        if not _SHA256_HEX.fullmatch(expected):
            raise ValueError("backup checksum file is empty or malformed")
        if digest != expected:
            raise ValueError("backup checksum does not match")

    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        integrity = connection.execute("PRAGMA quick_check").fetchone()
        if integrity is None or integrity[0] != "ok":
            raise ValueError(f"SQLite integrity check failed: {integrity}")
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        missing = REQUIRED_TABLES - tables
        if missing:
            raise ValueError(f"backup is missing required tables: {', '.join(sorted(missing))}")
    finally:
        connection.close()
    return {"path": str(path), "sha256": digest, "tables": sorted(tables)}


def _unlink_sqlite_files(path: Path) -> None:
    """Remove a SQLite file and any accompanying WAL/SHM/journal sidecars."""
    path.unlink(missing_ok=True)
    for suffix in _SQLITE_SIDECARS:
        path.with_name(path.name + suffix).unlink(missing_ok=True)


def _prune_stale_temps(
    output_dir: Path, *, max_age_seconds: float = STALE_TMP_AGE_SECONDS
) -> None:
    """Remove leftover .tmp-shoes-* files old enough not to belong to a concurrent backup."""
    cutoff = time.time() - max_age_seconds
    for candidate in output_dir.glob(".tmp-shoes-*"):
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISREG(info.st_mode) and info.st_mtime <= cutoff:
            candidate.unlink(missing_ok=True)


def _sqlite_snapshot(source: Path, destination: Path) -> None:
    with (
        closing(sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)) as source_connection,
        closing(sqlite3.connect(destination)) as destination_connection,
    ):
        source_connection.backup(destination_connection)
        # Snapshots from a WAL source inherit WAL in their header; switching to
        # DELETE ensures later read-only verify/drill calls never leave -shm/-wal files.
        mode = destination_connection.execute("PRAGMA journal_mode=DELETE").fetchone()
        if mode is None or mode[0].lower() != "delete":
            raise ValueError(f"failed to switch snapshot journal mode to DELETE: {mode}")
    destination.chmod(0o600)


def create_backup(source: Path, output_dir: Path, *, keep: int = 14) -> Path:
    source = source.resolve()
    output_dir = output_dir.resolve()
    if not source.is_file():
        raise ValueError(f"source database does not exist: {source}")
    if keep < 1:
        raise ValueError("keep must be at least 1")
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = _timestamp()
    destination = output_dir / f"shoes-{timestamp}.db"
    checksum_path = destination.with_suffix(destination.suffix + ".sha256")
    # Snapshot and verify under a name the retention glob never matches; only a
    # verified snapshot is renamed into place, so a failure cannot take a slot.
    pending = output_dir / f".tmp-shoes-{timestamp}.db"
    try:
        _sqlite_snapshot(source, pending)
        metadata = verify_backup(pending, check_checksum=False)
        checksum_path.write_text(f"{metadata['sha256']}  {destination.name}\n", encoding="ascii")
        checksum_path.chmod(0o600)
        pending.replace(destination)
    except BaseException:
        _unlink_sqlite_files(pending)
        checksum_path.unlink(missing_ok=True)
        raise

    # Coarse filesystem clocks give back-to-back snapshots equal mtimes; the UTC
    # timestamp in the managed name breaks the tie so the newest is never removed.
    backups = sorted(
        output_dir.glob("shoes-*.db"), key=lambda path: (path.stat().st_mtime_ns, path.name)
    )
    for stale in backups[:-keep]:
        if stale.resolve() == source:
            continue
        _unlink_sqlite_files(stale)
        stale.with_suffix(stale.suffix + ".sha256").unlink(missing_ok=True)
    _prune_stale_temps(output_dir)
    return destination


def _lock_destination(destination: Path) -> sqlite3.Connection:
    """Open the restore target and hold an exclusive lock on it.

    Raises ValueError while another connection uses it, and sqlite3.DatabaseError
    when the existing file is not a SQLite database at all.
    """
    connection = sqlite3.connect(destination, timeout=0)
    # SQLite recovers/checkpoints any old WAL itself. Switching journal mode
    # refuses active WAL connections; the retained exclusive lock prevents
    # another writer from entering while taking the safety copy/restoring.
    try:
        connection.execute("PRAGMA journal_mode=DELETE")
        connection.execute("PRAGMA locking_mode=EXCLUSIVE")
        connection.execute("BEGIN EXCLUSIVE")
        connection.commit()
    except sqlite3.OperationalError as exc:
        connection.close()
        raise ValueError(
            "destination database is busy; stop all servers/workers before restore"
        ) from exc
    except sqlite3.DatabaseError:
        connection.close()
        raise
    return connection


def _foreign_file(path: Path) -> bool:
    """True for an existing non-empty file that SQLite would refuse to open."""
    if not path.is_file() or path.stat().st_size == 0:
        return False
    with path.open("rb") as handle:
        return handle.read(len(_SQLITE_HEADER)) != _SQLITE_HEADER


def _safety_path(destination: Path) -> Path:
    return destination.with_name(
        f"{destination.stem}.pre-restore-{_timestamp()}{destination.suffix}"
    )


def _move_aside(destination: Path) -> Path:
    """Keep an unreadable target's bytes (and journal files) as the safety copy."""
    safety = _safety_path(destination)
    destination.rename(safety)
    for suffix in _SQLITE_SIDECARS:
        sidecar = destination.with_name(destination.name + suffix)
        if sidecar.exists():
            sidecar.rename(safety.with_name(safety.name + suffix))
    safety.chmod(0o600)
    return safety


def _copy_aside(target_connection: sqlite3.Connection, destination: Path) -> Path:
    """Copy the current target as-is; it may be empty, damaged or missing tables."""
    safety = _safety_path(destination)
    with closing(sqlite3.connect(safety)) as safety_connection:
        target_connection.backup(safety_connection)
    safety.chmod(0o600)
    return safety


def restore_backup(backup: Path, destination: Path, *, confirmation: str) -> Path | None:
    if confirmation != "RESTORE":
        raise ValueError("restore requires --confirm RESTORE")
    backup = backup.resolve()
    destination = destination.resolve()
    if backup == destination:
        raise ValueError("backup and destination must be different files")
    verify_backup(backup)
    destination.parent.mkdir(parents=True, exist_ok=True)

    safety_backup: Path | None = None
    existed = destination.exists()
    # Move a non-SQLite target (and its journal files) aside before SQLite touches
    # them; it cannot be opened, so no running server can hold it either.
    if _foreign_file(destination):
        safety_backup = _move_aside(destination)
    try:
        target = _lock_destination(destination)
    except sqlite3.DatabaseError:
        if not existed or safety_backup is not None:
            raise
        safety_backup = _move_aside(destination)
        target = _lock_destination(destination)
    with (
        closing(sqlite3.connect(f"file:{backup}?mode=ro", uri=True)) as source_connection,
        closing(target) as target_connection,
    ):
        if safety_backup is None and existed:
            safety_backup = _copy_aside(target_connection, destination)
        # Restore through the database connection, never replace a main file
        # underneath WAL/SHM files or SQLite's locking protocol.
        source_connection.backup(target_connection)
        integrity = target_connection.execute("PRAGMA quick_check").fetchone()
        if integrity is None or integrity[0] != "ok":
            raise ValueError(f"restored database integrity check failed: {integrity}")
    destination.chmod(0o600)
    verify_backup(destination, check_checksum=False)
    return safety_backup


def logical_summary(path: Path) -> dict[str, object]:
    """Hash schema and ordered row values without exposing any records."""
    digest = hashlib.sha256()
    counts: dict[str, int] = {}
    with closing(sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)) as connection:
        for definition in connection.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"
        ):
            digest.update(repr(tuple(definition)).encode())
        tables = connection.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall()
        for name, schema in tables:
            digest.update(repr((name, schema)).encode())
            quoted = '"' + name.replace('"', '""') + '"'
            columns = connection.execute(f"PRAGMA table_info({quoted})").fetchall()
            order = ','.join(str(index + 1) for index in range(len(columns)))
            count = 0
            for row in connection.execute(f"SELECT * FROM {quoted} ORDER BY {order}"):
                encoded = repr(tuple(row)).encode()
                digest.update(len(encoded).to_bytes(8, "big"))
                digest.update(encoded)
                count += 1
            counts[name] = count
        version = 0
        if "schema_metadata" in counts:
            row = connection.execute(
                "SELECT value FROM schema_metadata WHERE key='schema_version'"
            ).fetchone()
            version = int(row[0]) if row else 0
    return {"logical_sha256": digest.hexdigest(), "row_counts": counts, "schema_version": version}


def drill_backup(backup: Path) -> dict[str, object]:
    """Restore only into a private temporary directory, never an operator-supplied DB."""
    metadata = verify_backup(backup)
    expected = logical_summary(backup)
    with tempfile.TemporaryDirectory(prefix="running-shoes-restore-drill-") as directory:
        restored = Path(directory) / "restored.db"
        restore_backup(backup, restored, confirmation="RESTORE")
        with closing(sqlite3.connect(f"file:{restored}?mode=ro", uri=True)) as connection:
            if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("restored database failed full integrity check")
        actual = logical_summary(restored)
        if actual != expected:
            raise ValueError("restored database content or schema does not match backup")
    return {**metadata, **actual, "restore_drill": "passed"}


def main() -> None:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create")
    create.add_argument("--source", type=Path, required=True)
    create.add_argument("--output-dir", type=Path, required=True)
    create.add_argument("--keep", type=int, default=14)

    verify = subparsers.add_parser("verify")
    verify.add_argument("--backup", type=Path, required=True)

    drill = subparsers.add_parser("drill", help="restore and verify a disposable isolated copy")
    drill.add_argument("--backup", type=Path, required=True)

    restore = subparsers.add_parser("restore")
    restore.add_argument("--backup", type=Path, required=True)
    restore.add_argument("--destination", type=Path, required=True)
    restore.add_argument("--confirm", required=True)

    args = parser.parse_args()
    if args.command == "create":
        path = create_backup(args.source, args.output_dir, keep=args.keep)
        print(f"Backup created and verified: {path}")
    elif args.command == "verify":
        metadata = verify_backup(args.backup)
        print(f"Backup verified: {metadata['path']} sha256={metadata['sha256']}")
    elif args.command == "drill":
        result = drill_backup(args.backup)
        print(f"Isolated restore drill passed: {args.backup.resolve()} sha256={result['sha256']}")
    else:
        safety = restore_backup(args.backup, args.destination, confirmation=args.confirm)
        print(f"Backup restored to: {args.destination.resolve()}")
        if safety:
            print(f"Pre-restore safety snapshot: {safety}")


if __name__ == "__main__":
    main()

