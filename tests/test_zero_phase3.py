"""Phase 3 regression tests: database integrity, migrations, backup/restore.

Covers schema versioning, backup-before-migrate on a legacy (pre-versioning)
database with live data, verified backup/restore round-trip at the
ZeroStudio level, corrupt-backup rejection, corruption detection, rollback
of an interrupted (uncommitted) transaction, doctor integration, CLI
db commands, and the web database endpoints. All state lives in temp dirs;
the real studio_data DB is never touched by these tests.
"""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from zero.app import ZeroStudio
from zero.cli import main as cli_main
from zero.core.db import MIGRATIONS, SCHEMA_VERSION, Database, verify_database_file
from zero.errors import ZeroError
from zero.web import create_app


def _insert_project(conn: sqlite3.Connection, project_id: str, name: str) -> None:
    conn.execute(
        "INSERT INTO projects(id, name, kind, description, root, status,"
        " created_at, updated_at) VALUES (?, ?, 'general', '', ?, 'active',"
        " '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
        (project_id, name, f"/tmp/{project_id}"),
    )


class _EnvScrubTestCase(unittest.TestCase):
    """Scrub ZERO_* data-dir env vars so studios stay in the temp dir.

    ZeroConfig honours ZERO_DATA_DIR/ZERO_DB_PATH/... overrides; a leaked
    value from another suite (or the developer shell) would silently point
    every studio at a shared database and break count-based assertions.
    """

    _VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
             "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")

    def _scrub_env(self) -> None:
        self._saved_env = {k: os.environ.pop(k) for k in self._VARS if k in os.environ}

    def _restore_env(self) -> None:
        os.environ.update(getattr(self, "_saved_env", {}))


class TestSchemaAndIntegrity(unittest.TestCase):
    def test_fresh_database_reports_current_schema_and_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "zero.db")
            try:
                self.assertEqual(db.schema_version(), SCHEMA_VERSION)
                self.assertEqual(SCHEMA_VERSION, len(MIGRATIONS))
                report = db.integrity_report()
                self.assertTrue(report["ok"], report)
                self.assertEqual(report["integrity"], "ok")
                self.assertEqual(report["foreign_key_violations"], 0)
                self.assertTrue(report["schema_current"])
                self.assertEqual(report["tables"]["projects"], 0)
            finally:
                db.close()

    def test_verify_file_is_read_only_and_honest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "zero.db"
            db = Database(path)
            db.execute(
                "INSERT INTO projects(id, name, root, created_at, updated_at)"
                " VALUES ('prj_a', 'A', '/tmp/a', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')")
            db.close()
            before = path.stat().st_mtime_ns
            report = verify_database_file(path)
            self.assertTrue(report["read_only"])
            self.assertTrue(report["ok"], report)
            self.assertEqual(report["tables"]["projects"], 1)
            self.assertEqual(path.stat().st_mtime_ns, before)

    def test_verify_detects_truncated_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "zero.db"
            db = Database(path)
            db.execute("INSERT INTO settings(key, value) VALUES ('k', 'v')")
            db.close()
            data = path.read_bytes()
            path.write_bytes(data[: max(64, len(data) // 3)])
            report = verify_database_file(path)
            self.assertFalse(report["ok"], report)

    def test_verify_missing_file(self):
        report = verify_database_file(Path(tempfile.gettempdir()) / "definitely-missing-zero.db")
        self.assertFalse(report["ok"])
        self.assertEqual(report["error"], "not found")


class TestMigrationSafety(unittest.TestCase):
    def test_legacy_database_migrates_with_prebackup_and_data_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "zero.db"
            # Legacy shape: migration-1 tables exist, no schema_version rows.
            conn = sqlite3.connect(path)
            conn.executescript(MIGRATIONS[0])
            _insert_project(conn, "prj_legacy", "Legacy Project")
            conn.commit()
            conn.execute("DELETE FROM schema_version")
            conn.commit()
            conn.close()

            db = Database(path)
            try:
                self.assertEqual(db.schema_version(), SCHEMA_VERSION)
                row = db.one("SELECT name FROM projects WHERE id = 'prj_legacy'")
                self.assertIsNotNone(row)
                self.assertEqual(row["name"], "Legacy Project")
                backups = sorted((root / "backups").glob("*-pre-migration-*.db"))
                self.assertTrue(backups, "pre-migration snapshot missing")
                report = verify_database_file(backups[-1])
                self.assertTrue(report["ok"], report)
                self.assertEqual(report["tables"]["projects"], 1)
            finally:
                db.close()

    def test_reopen_does_not_remigrate_or_rebackup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "zero.db"
            Database(path).close()
            db = Database(path)
            try:
                self.assertEqual(db.migrate(), [])
                self.assertFalse((root / "backups").exists())
            finally:
                db.close()


class TestInterruptedTransaction(unittest.TestCase):
    def test_uncommitted_write_rolls_back_on_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "zero.db"
            db = Database(path)
            db.execute(
                "INSERT INTO projects(id, name, root, created_at, updated_at)"
                " VALUES ('prj_kept', 'Kept', '/tmp/k', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')")
            db.close()

            # Simulate a crash mid-transaction: write, never commit, vanish.
            raw = sqlite3.connect(path)
            raw.execute("BEGIN IMMEDIATE")
            _insert_project(raw, "prj_lost", "Lost")
            raw.close()  # closing with an open transaction rolls it back

            reopened = Database(path)
            try:
                ids = {r["id"] for r in reopened.query("SELECT id FROM projects")}
                self.assertEqual(ids, {"prj_kept"})
                self.assertTrue(reopened.integrity_report()["ok"])
            finally:
                reopened.close()


class TestBackupRestoreStudio(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root)

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass
        self._restore_env()

    def test_backup_is_verified_and_matches_live_counts(self):
        self.studio.create_project("Backup Alpha")
        backup = self.studio.backup_database()
        self.assertTrue(Path(backup).is_file())
        report = verify_database_file(backup)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["tables"]["projects"], 1)  # only Alpha (no default project)
        self.assertTrue(report["schema_current"])

    def test_restore_rolls_back_to_backup_point_with_safety_copy(self):
        self.studio.create_project("Keep Me")
        backup = self.studio.backup_database()
        self.studio.create_project("Delete Me")
        names = {p["name"] for p in self.studio.list_projects()}
        self.assertIn("Delete Me", names)

        result = self.studio.restore_database(backup)
        self.assertTrue(Path(result["safety_backup"]).is_file())
        self.assertTrue(result["report"]["ok"], result["report"])

        names = {p["name"] for p in self.studio.list_projects()}
        self.assertIn("Keep Me", names)
        self.assertNotIn("Delete Me", names)
        # The safety snapshot holds the pre-restore state (both projects).
        safety = verify_database_file(result["safety_backup"])
        self.assertTrue(safety["ok"], safety)
        self.assertEqual(safety["tables"]["projects"], 2)

    def test_restore_rejects_corrupt_backup_and_leaves_live_db(self):
        self.studio.create_project("Still Here")
        corrupt = self.root / "corrupt.db"
        corrupt.write_bytes(b"this is not a sqlite database at all" * 64)
        with self.assertRaises(ZeroError):
            self.studio.restore_database(str(corrupt))
        names = {p["name"] for p in self.studio.list_projects()}
        self.assertIn("Still Here", names)
        self.assertTrue(self.studio.database_status()["ok"])

    def test_restore_rejects_live_database_itself(self):
        with self.assertRaises(ZeroError):
            self.studio.restore_database(str(self.studio.config.db_path))

    def test_doctor_database_check_uses_integrity(self):
        doctor = self.studio.doctor()
        checks = {c["check"]: c for c in doctor["checks"]}
        self.assertIn("database", checks)
        self.assertTrue(checks["database"]["ok"], checks["database"])
        self.assertIn("integrity ok", checks["database"]["detail"])
        self.assertTrue(doctor["database"]["ok"])

    def test_doctor_reports_storage_usage(self):
        project = self.studio.create_project("Heavy Project")
        root = Path(self.studio.projects.get(project["id"]).root)
        (root / "blob.bin").write_bytes(b"x" * 12345)
        storage = self.studio.doctor()["storage"]
        self.assertGreaterEqual(storage["bytes"], 12345)
        self.assertGreaterEqual(storage["projects_bytes"], 12345)
        self.assertGreaterEqual(storage["files"], 1)
        largest = storage["largest_projects"]
        self.assertEqual(largest[0]["name"], "Heavy Project")
        self.assertGreaterEqual(largest[0]["bytes"], 12345)
        sizes = [item["bytes"] for item in largest]
        self.assertEqual(sizes, sorted(sizes, reverse=True))

    def test_doctor_flags_unavailable_configured_tts_route(self):
        self.studio.providers.config.set("provider.tts", "piper_tts")
        with mock.patch.dict(os.environ, {
                "ZERO_PIPER_BIN": "", "ZERO_PIPER_VOICE": ""}):
            doctor = self.studio.doctor()
        checks = {c["check"]: c for c in doctor["checks"]}
        self.assertIn("configured piper_tts unavailable",
                      checks["text_to_speech"]["detail"])

    def test_web_database_endpoints(self):
        client = create_app(self.studio, api_token="").test_client()
        status = client.get("/api/database")
        self.assertEqual(status.status_code, 200)
        self.assertTrue(status.get_json()["ok"])
        made = client.post("/api/database/backup")
        self.assertEqual(made.status_code, 201)
        self.assertTrue(Path(made.get_json()["backup"]).is_file())


class TestCliDatabaseCommands(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass
        self._restore_env()

    def _run_main(self, argv):
        # cli.main() closes the studio it opened (finally block), so each
        # invocation gets a fresh ZeroStudio.open() on the same root.
        out = io.StringIO()
        with mock.patch("zero.cli._open",
                        side_effect=lambda: ZeroStudio.open(self.root_path)), \
                contextlib.redirect_stdout(out):
            code = cli_main(argv)
        return code, out.getvalue()

    def test_db_status_and_verify(self):
        code, out = self._run_main(["db-status"])
        self.assertEqual(code, 0)
        self.assertIn('"ok": true', out)
        code, out = self._run_main(["db-verify", str(self.studio.config.db_path)])
        self.assertEqual(code, 0)
        self.assertIn('"read_only": true', out)
        code, _ = self._run_main(["db-verify", str(Path(self.tmp.name) / "missing.db")])
        self.assertEqual(code, 1)

    def test_restore_db_command(self):
        self.studio.create_project("Cli Keep")
        backup = self.studio.backup_database()
        self.studio.create_project("Cli Drop")
        # Close the harness connection so the restore can replace the file
        # cleanly on Windows; state is re-read through a fresh open below.
        self.studio.close()
        code, out = self._run_main(["restore-db", backup])
        self.assertEqual(code, 0)
        self.assertIn("safety_backup", out)
        self.studio = ZeroStudio.open(self.root_path)
        names = {p["name"] for p in self.studio.list_projects()}
        self.assertIn("Cli Keep", names)
        self.assertNotIn("Cli Drop", names)


if __name__ == "__main__":
    unittest.main()
