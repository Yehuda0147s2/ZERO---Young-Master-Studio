"""Phase 14 regression tests: Command Center integration.

Covers the unified snapshot shape on a real studio (doctor/database/
projects/workflows/providers/studios/events), project filtering, limit
validation, attention derivation and status normalization via a stub
studio, the dashboard card, and CLI/web surfaces. Read-only: nothing is
approved or executed.
"""
from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from zero.app import ZeroStudio
from zero.cli import main as cli_main
from zero.command_center import CommandCenter
from zero.errors import NotFound, ValidationError
from zero.web import create_app

_DATA_DIR_VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
                  "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")


class _FakeDb:
    def recent_events(self, limit=20):
        return [{"id": 3, "kind": "workflow.created", "workflow_id": "wf_1",
                 "task_id": None, "project_id": "prj_1", "ts": "2026-01-01",
                 "payload": {}}][:limit]


class _FakeStudio:
    def __init__(self):
        self.db = _FakeDb()

    def list_projects(self, include_archived=False):
        return [{"id": "prj_1", "name": "Demo", "kind": "short",
                 "status": "active", "created_at": "2026-01-01"}]

    def workflows(self, project_id=None, limit=20):
        return [{"id": "wf_1", "name": "Demo wf", "project_id": "prj_1",
                 "status": "WorkflowStatus.FAILED", "error": "boom",
                 "updated_at": "2026-01-01"}][:limit]

    def pending_approvals(self):
        return [{"task_id": "tsk_1", "task_name": "Publish?",
                 "project_id": "prj_1"}]

    def doctor(self):
        return {
            "ready": False,
            "product": "ZERO",
            "version": "2.0.1",
            "credit": "brand",
            "checks": [
                {"check": "ffmpeg", "ok": True, "required": True},
                {"check": "database", "ok": False, "required": True},
            ],
            "database": {"ok": False, "integrity": "malformed",
                         "schema_version": 1, "expected_schema_version": 1},
        }

    def provider_registry(self):
        return {
            "summary": {"total": 1, "available": 1},
            "capabilities": {},
            "gaps": [{"capability": "image", "note": "none"}],
        }

    def studio_status(self):
        return [{"id": "music", "title": "Music Studio",
                 "available": True, "status": "ready"}]


class TestCommandCenterUnit(unittest.TestCase):
    def test_attention_and_normalization(self):
        snap = CommandCenter(_FakeStudio()).snapshot(limit=5)
        self.assertFalse(snap["ready"])
        self.assertEqual(snap["workflows"]["status_counts"], {"failed": 1})
        self.assertEqual(snap["doctor"]["required_failed"], ["database"])
        joined = " ".join(snap["attention"])
        self.assertIn("waiting for approval", joined)
        self.assertIn("required doctor check failed: database", joined)
        self.assertIn("database integrity check failed", joined)
        self.assertIn("failed", joined)
        self.assertIn("provider capability gap", joined)
        self.assertEqual(snap["recent_events"][0]["kind"], "workflow.created")

    def test_limit_validation(self):
        center = CommandCenter(_FakeStudio())
        for bad in (0, 101, "five", True, 2.5):
            with self.assertRaises(ValidationError):
                center.snapshot(limit=bad)


class _EnvScrubTestCase(unittest.TestCase):
    def _scrub_env(self) -> None:
        self._saved_env = {k: os.environ.pop(k) for k in _DATA_DIR_VARS if k in os.environ}

    def _restore_env(self) -> None:
        os.environ.update(getattr(self, "_saved_env", {}))


class TestCommandCenterIntegration(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase14 Center Test")
        self.pid = self.project["id"]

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

    def test_snapshot_shape(self):
        snap = self.studio.command_center(limit=10)
        self.assertEqual(snap["projects"]["total"], 1)
        self.assertEqual(snap["projects"]["items"][0]["id"], self.pid)
        self.assertTrue(snap["database"]["ok"])
        self.assertEqual(snap["studios"]["total"], 13)
        self.assertIn("text", snap["providers"]["capabilities"])
        self.assertIn("recent_events", snap)
        self.assertIn("attention", snap)

    def test_snapshot_with_workflow_and_project_filter(self):
        wf_id = self.studio.submit(
            self.pid, "make something", kind="short", start=False)
        snap = self.studio.command_center(limit=10, project_id=self.pid)
        self.assertEqual(snap["project_id"], self.pid)
        self.assertEqual(snap["projects"]["total"], 1)
        ids = [w["id"] for w in snap["workflows"]["recent"]]
        self.assertIn(wf_id, ids)
        with self.assertRaises(NotFound):
            self.studio.command_center(project_id="prj_missing")

    def test_web_and_dashboard(self):
        client = create_app(self.studio, api_token="").test_client()
        ok = client.get("/api/command-center?limit=5")
        self.assertEqual(ok.status_code, 200)
        data = ok.get_json()
        self.assertEqual(data["studios"]["total"], 13)
        self.assertEqual(client.get(
            "/api/command-center?limit=five").status_code, 400)
        self.assertEqual(client.get(
            "/api/command-center?limit=999").status_code, 400)
        self.assertEqual(client.get(
            "/api/command-center?project_id=prj_missing").status_code, 404)
        page = client.get("/").get_data(as_text=True)
        self.assertIn("Command Center", page)
        self.assertIn("/dashboard.js", page)
        js = client.get("/dashboard.js").get_data(as_text=True)
        self.assertIn("loadCommandCenter", js)
        self.assertIn("/api/command-center", js)

    def _run_main(self, argv):
        out = io.StringIO()
        with mock.patch("zero.cli._open",
                        side_effect=lambda: ZeroStudio.open(self.root_path)), \
                contextlib.redirect_stdout(out):
            code = cli_main(argv)
        return code, out.getvalue()

    def test_cli_command_center(self):
        self.studio.close()
        code, out = self._run_main(["command-center", "--limit", "5"])
        self.assertEqual(code, 0)
        self.assertIn('"ready"', out)
        self.assertIn('"pending_approvals"', out)
        self.assertIn('"studios"', out)
        code, out = self._run_main(
            ["command-center", "--project", self.pid])
        self.assertEqual(code, 0)
        self.assertIn(self.pid, out)
        self.studio = ZeroStudio.open(self.root_path)


if __name__ == "__main__":
    unittest.main()
