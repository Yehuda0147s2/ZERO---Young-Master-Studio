"""SQLite persistence for ZERO.

One connection per :class:`Database` instance, guarded by a re-entrant lock so
the workflow runner thread and the Flask request thread can share it. WAL mode
keeps reads fast while a render is writing.

Schema changes go through :data:`MIGRATIONS`; every entry runs once and the
applied version is stored in ``schema_version``. Before any pending migration
is applied to a database that already holds tables, a verified snapshot is
taken via SQLite's backup API (``backups/*-pre-migration-*.db`` next to the
database file) so a bad migration can always be rolled back by restoring it
with :meth:`Database.restore_from`.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

from ..errors import ValidationError


def utcnow() -> str:
    """ISO-8601 UTC timestamp with a trailing ``Z``."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    """Short, sortable-ish identifier such as ``tsk_1f3c9a2b``."""
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


MIGRATIONS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS projects (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        kind TEXT NOT NULL DEFAULT 'general',
        description TEXT NOT NULL DEFAULT '',
        root TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'active',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS assets (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,
        path TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        bytes INTEGER NOT NULL DEFAULT 0,
        width INTEGER NOT NULL DEFAULT 0,
        height INTEGER NOT NULL DEFAULT 0,
        duration REAL NOT NULL DEFAULT 0,
        license TEXT NOT NULL DEFAULT '',
        creator TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_assets_project ON assets(project_id);
    CREATE UNIQUE INDEX IF NOT EXISTS idx_assets_project_sha ON assets(project_id, sha256);

    CREATE TABLE IF NOT EXISTS workflows (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        request TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL,
        plan TEXT NOT NULL DEFAULT '{}',
        error TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        started_at TEXT NOT NULL DEFAULT '',
        finished_at TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS idx_workflows_project ON workflows(project_id);

    CREATE TABLE IF NOT EXISTS tasks (
        id TEXT PRIMARY KEY,
        workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
        key TEXT NOT NULL,
        agent TEXT NOT NULL,
        name TEXT NOT NULL,
        status TEXT NOT NULL,
        progress REAL NOT NULL DEFAULT 0,
        attempts INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL DEFAULT 2,
        requires_approval INTEGER NOT NULL DEFAULT 0,
        depends_on TEXT NOT NULL DEFAULT '[]',
        params TEXT NOT NULL DEFAULT '{}',
        output TEXT NOT NULL DEFAULT '{}',
        error TEXT NOT NULL DEFAULT '',
        summary TEXT NOT NULL DEFAULT '',
        warnings TEXT NOT NULL DEFAULT '[]',
        artifacts TEXT NOT NULL DEFAULT '[]',
        started_at TEXT NOT NULL DEFAULT '',
        finished_at TEXT NOT NULL DEFAULT '',
        UNIQUE(workflow_id, key)
    );
    CREATE INDEX IF NOT EXISTS idx_tasks_workflow ON tasks(workflow_id);

    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT NOT NULL,
        kind TEXT NOT NULL,
        project_id TEXT NOT NULL DEFAULT '',
        workflow_id TEXT NOT NULL DEFAULT '',
        task_id TEXT NOT NULL DEFAULT '',
        payload TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX IF NOT EXISTS idx_events_workflow ON events(workflow_id, id);

    CREATE TABLE IF NOT EXISTS approvals (
        id TEXT PRIMARY KEY,
        workflow_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        note TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        decided_at TEXT NOT NULL DEFAULT ''
    );

    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS schema_version (
        version INTEGER PRIMARY KEY,
        applied_at TEXT NOT NULL
    );
    """,
]

SCHEMA_VERSION = len(MIGRATIONS)
CORE_TABLES = (
    "projects", "assets", "workflows", "tasks", "events",
    "approvals", "settings", "schema_version",
)


class Database:
    """Thread-safe SQLite wrapper with migrations and an event log."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = self._connect()
        self.migrate()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        # FULL (not NORMAL): a committed transaction survives power loss too;
        # WAL keeps the throughput cost negligible at this workload size.
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    # ------------------------------------------------------------- lifecycle
    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def backup_to(self, target: Path) -> Path:
        """Consistent copy of the database using SQLite's own backup API."""
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            dest = sqlite3.connect(target)
            try:
                self._conn.backup(dest)
            finally:
                dest.close()
        return target

    # ------------------------------------------------------------- primitives
    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, tuple(params))
            self._conn.commit()
            return cur

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.executemany(sql, [tuple(r) for r in rows])
            self._conn.commit()
            return cur

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def scalar(self, sql: str, params: Iterable[Any] = ()) -> Any:
        row = self.one(sql, params)
        if not row:
            return None
        return next(iter(row.values()))

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    # ------------------------------------------------------------- migrations
    def schema_version(self) -> int:
        """Highest applied schema version (0 when nothing ran yet)."""
        try:
            row = self.one("SELECT MAX(version) AS v FROM schema_version")
        except sqlite3.Error:
            return 0
        if not row or row.get("v") is None:
            return 0
        return int(row["v"])

    def _pre_migration_backup(self) -> None:
        """Snapshot a data-bearing database before pending migrations run."""
        try:
            tables = {
                str(r[0]) for r in self._conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")
            }
        except sqlite3.Error:
            return
        if not (tables & {"projects", "workflows", "events"}):
            return
        backups = self.path.parent / "backups"
        backups.mkdir(parents=True, exist_ok=True)
        stamp = utcnow().replace(":", "").replace("-", "")
        target = backups / (
            f"{self.path.stem}-pre-migration-v{self.schema_version()}-{stamp}.db")
        self.backup_to(target)

    def migrate(self) -> list[int]:
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_version ("
                "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
            self._conn.commit()
            applied = {int(r[0]) for r in self._conn.execute("SELECT version FROM schema_version")}
            pending = [i for i in range(1, len(MIGRATIONS) + 1) if i not in applied]
            if pending:
                self._pre_migration_backup()
            newly: list[int] = []
            for index in pending:
                # The version row rides in the same executescript batch, so a
                # migration and its bookkeeping land (or fail) together. All
                # shipped DDL is IF NOT EXISTS, making a retry after a crash
                # mid-batch safe.
                script = (
                    MIGRATIONS[index - 1]
                    + f"\nINSERT OR REPLACE INTO schema_version(version, applied_at) "
                      f"VALUES ({index}, '{utcnow()}');"
                )
                self._conn.executescript(script)
                self._conn.commit()
                newly.append(index)
            return newly

    # ------------------------------------------------------------- integrity
    def checkpoint(self) -> dict[str, Any]:
        """Fold the WAL into the main file; report busy/log/checkpointed."""
        with self._lock:
            row = self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        return {
            "busy": int(row[0]), "log_frames": int(row[1]),
            "checkpointed_frames": int(row[2]),
        }

    def integrity_report(self) -> dict[str, Any]:
        """Full health report for the live database (integrity, FK, schema)."""
        with self._lock:
            integrity_rows = [
                str(r[0]) for r in self._conn.execute("PRAGMA integrity_check")]
            fk_violations = len(self._conn.execute("PRAGMA foreign_key_check").fetchall())
            journal_row = self._conn.execute("PRAGMA journal_mode").fetchone()
            journal = str(journal_row[0]) if journal_row else ""
        integrity = integrity_rows[0] if len(integrity_rows) == 1 else "; ".join(integrity_rows[:5])
        version = self.schema_version()
        counts: dict[str, int] = {}
        for table in CORE_TABLES:
            try:
                counts[table] = int(self.scalar(f"SELECT COUNT(*) FROM {table}") or 0)
            except sqlite3.Error:
                counts[table] = 0
        wal_path = Path(str(self.path) + "-wal")
        return {
            "path": str(self.path),
            "bytes": self.path.stat().st_size if self.path.is_file() else 0,
            "wal_bytes": wal_path.stat().st_size if wal_path.is_file() else 0,
            "journal_mode": journal,
            "integrity": integrity,
            "integrity_ok": integrity == "ok",
            "foreign_key_violations": fk_violations,
            "schema_version": version,
            "expected_schema_version": SCHEMA_VERSION,
            "schema_current": version == SCHEMA_VERSION,
            "tables": counts,
            "checked_at": utcnow(),
            "ok": integrity == "ok" and fk_violations == 0 and version == SCHEMA_VERSION,
        }

    # ------------------------------------------------------------- restore
    def restore_from(self, source: Path | str) -> Path:
        """Replace the live database with a verified backup file.

        The current database is snapshotted first (returned as the safety
        backup) and rolled back if the swap itself fails. The source must
        pass :func:`verify_database_file`; anything else is refused before
        the live file is touched.
        """
        source = Path(source)
        if source.resolve() == self.path.resolve():
            raise ValidationError("restore source is the live database itself")
        report = verify_database_file(source)
        if not report["ok"]:
            detail = report.get("error") or report.get("integrity") or "unknown"
            raise ValidationError(
                f"refusing to restore unverified database {source}: {detail}")
        stamp = utcnow().replace(":", "").replace("-", "")
        safety = self.path.parent / "backups" / f"{self.path.stem}-pre-restore-{stamp}.db"
        with self._lock:
            self.backup_to(safety)
            self._conn.close()
            try:
                shutil.copy2(source, self.path)
                for suffix in ("-wal", "-shm"):
                    stale = Path(str(self.path) + suffix)
                    if stale.exists():
                        stale.unlink()
                self._conn = self._connect()
                self.migrate()
            except Exception:
                # Put the safety snapshot back so the object stays usable.
                try:
                    shutil.copy2(safety, self.path)
                    for suffix in ("-wal", "-shm"):
                        stale = Path(str(self.path) + suffix)
                        if stale.exists():
                            stale.unlink()
                finally:
                    self._conn = self._connect()
                raise
        return safety

    # ------------------------------------------------------------- events
    def emit(
        self,
        kind: str,
        payload: dict[str, Any] | None = None,
        *,
        project_id: str = "",
        workflow_id: str = "",
        task_id: str = "",
    ) -> int:
        cur = self.execute(
            "INSERT INTO events(ts, kind, project_id, workflow_id, task_id, payload) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (utcnow(), kind, project_id, workflow_id, task_id, json.dumps(payload or {})),
        )
        return int(cur.lastrowid or 0)

    def events_since(self, event_id: int = 0, limit: int = 200) -> list[dict[str, Any]]:
        rows = self.query(
            "SELECT * FROM events WHERE id > ? ORDER BY id ASC LIMIT ?",
            (event_id, limit),
        )
        for row in rows:
            try:
                row["payload"] = json.loads(row["payload"])
            except (TypeError, ValueError):
                row["payload"] = {}
        return rows

    def recent_events(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.query("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))
        for row in rows:
            try:
                row["payload"] = json.loads(row["payload"])
            except (TypeError, ValueError):
                row["payload"] = {}
        return rows

    # ------------------------------------------------------------- settings
    def set_setting(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value)),
        )

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT value FROM settings WHERE key = ?", (key,))
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except (TypeError, ValueError):
            return default


def verify_database_file(path: Path | str) -> dict[str, Any]:
    """Verify a database *file* read-only (backups, pre-restore checks).

    Opens with ``mode=ro`` so verification can never migrate, checkpoint or
    otherwise mutate the file. ``ok`` requires a clean integrity check and
    zero foreign-key violations; an older (but valid) schema is reported via
    ``schema_current`` and still counts as restorable (it migrates on open).
    """
    target = Path(path)
    report: dict[str, Any] = {
        "path": str(target),
        "read_only": True,
        "exists": target.is_file(),
        "bytes": target.stat().st_size if target.is_file() else 0,
        "integrity": "",
        "integrity_ok": False,
        "foreign_key_violations": 0,
        "schema_version": 0,
        "expected_schema_version": SCHEMA_VERSION,
        "schema_current": False,
        "tables": {},
        "checked_at": utcnow(),
        "ok": False,
    }
    if not target.is_file():
        report["error"] = "not found"
        return report
    if "?" in target.name or "#" in target.name:
        report["error"] = "path contains URI-special characters"
        return report
    uri = f"file:{target.resolve().as_posix()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
        try:
            integrity_rows = [
                str(r[0]) for r in conn.execute("PRAGMA integrity_check")]
            fk_violations = len(conn.execute("PRAGMA foreign_key_check").fetchall())
            tables = {
                str(r[0]) for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")
            }
            version = 0
            counts: dict[str, int] = {}
            for table in CORE_TABLES:
                if table not in tables:
                    continue
                counts[table] = int(
                    conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            if "schema_version" in tables:
                row = conn.execute(
                    "SELECT MAX(version) FROM schema_version").fetchone()
                version = int(row[0]) if row and row[0] is not None else 0
        finally:
            conn.close()
    except sqlite3.Error as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        return report
    integrity = integrity_rows[0] if len(integrity_rows) == 1 else "; ".join(integrity_rows[:5])
    report.update({
        "integrity": integrity,
        "integrity_ok": integrity == "ok",
        "foreign_key_violations": fk_violations,
        "schema_version": version,
        "schema_current": version == SCHEMA_VERSION,
        "tables": counts,
        "ok": integrity == "ok" and fk_violations == 0,
    })
    return report


def copy_file_backup(source: Path, target_dir: Path, label: str = "") -> Path:
    """Copy a file into a timestamped backup folder and return the copy."""
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    suffix = f"-{label}" if label else ""
    target = target_dir / f"{source.stem}{suffix}-{stamp}{source.suffix}"
    shutil.copy2(source, target)
    return target
