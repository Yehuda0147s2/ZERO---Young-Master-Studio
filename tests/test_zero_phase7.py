"""Phase 7 regression tests: the shared production timeline.

Covers snapshot composition (edit timeline + brief stages + live workflow
states), saved-brief reuse, workflow/project mismatch rejection, the
production_timeline.json save round-trip, and CLI/web surfaces. All state
in temp dirs; nothing is rendered or executed.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from zero.app import ZeroStudio
from zero.cli import main as cli_main
from zero.core.projects import PROJECT_DOCUMENTS
from zero.errors import NotFound, ValidationError
from zero.production_timeline import SharedProductionTimeline
from zero.web import create_app

_DATA_DIR_VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
                  "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")


class _EnvScrubTestCase(unittest.TestCase):
    def _scrub_env(self) -> None:
        self._saved_env = {k: os.environ.pop(k) for k in _DATA_DIR_VARS if k in os.environ}

    def _restore_env(self) -> None:
        os.environ.update(getattr(self, "_saved_env", {}))


class TestSharedTimeline(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase7 Timeline Test")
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

    def test_document_allowlisted(self):
        self.assertIn("production_timeline.json", PROJECT_DOCUMENTS)

    def test_empty_project_snapshot(self):
        snap = self.studio.shared_timeline(self.pid)
        self.assertEqual(snap["project_id"], self.pid)
        self.assertEqual(snap["source"], "none")
        self.assertIsNone(snap["brief"])
        self.assertEqual(snap["stages"], [])
        self.assertEqual(snap["edit"]["duration"], 0.0)
        self.assertEqual(snap["edit"]["tracks"], [])
        self.assertTrue(snap["validation"]["ok"])
        self.assertEqual(snap["summary"]["clip_count"], 0)
        self.assertEqual(snap["summary"]["stage_count"], 0)

    def test_request_builds_stages(self):
        snap = self.studio.shared_timeline(self.pid, request="make a short")
        self.assertEqual(snap["source"], "request")
        brief = self.studio.production_brief(self.pid, "make a short")
        self.assertEqual([s["agent"] for s in snap["stages"]],
                         [p["agent"] for p in brief["phases"]])
        self.assertEqual([s["order"] for s in snap["stages"]],
                         list(range(len(snap["stages"]))))
        self.assertTrue(all(s["status"] == "planned" for s in snap["stages"]))
        self.assertIn("publish", snap["summary"]["approvals"])
        self.assertIn("video", snap["summary"]["studios"])
        anim = {s["key"]: s for s in snap["stages"]}["animation"]
        self.assertEqual(anim["depends_on"], ["video", "character"])
        self.assertEqual(anim["consumers"], ["publish", "quality"])

    def test_saved_brief_reused_without_request(self):
        self.studio.save_production_brief(self.pid, "make a short")
        snap = self.studio.shared_timeline(self.pid)
        self.assertEqual(snap["source"], "saved_brief")
        self.assertTrue(snap["stages"])
        self.assertEqual(snap["brief"]["kind"], "short")

    def test_workflow_states_overlay(self):
        wid = self.studio.submit(self.pid, "music please", kind="music", start=False)
        snap = self.studio.shared_timeline(
            self.pid, workflow_id=wid, request="music please", kind="music")
        self.assertEqual(len(snap["stages"]), 1)
        self.assertEqual(snap["stages"][0]["agent"], "music")
        self.assertNotEqual(snap["stages"][0]["status"], "planned")
        self.assertEqual(snap["workflow_id"], wid)

    def test_workflow_project_mismatch_rejected(self):
        other = self.studio.create_project("Other Project")
        wid = self.studio.submit(other["id"], "music", kind="music", start=False)
        with self.assertRaises(ValidationError):
            self.studio.shared_timeline(self.pid, workflow_id=wid)

    def test_unknown_project_and_workflow(self):
        with self.assertRaises(NotFound):
            self.studio.shared_timeline("prj_missing")
        with self.assertRaises(NotFound):
            self.studio.shared_timeline(self.pid, workflow_id="wfl_missing")

    def test_save_roundtrip(self):
        saved = self.studio.save_shared_timeline(
            self.pid, request="make a short")
        path = Path(saved["path"])
        self.assertTrue(path.is_file())
        self.assertEqual(path.name, "production_timeline.json")
        self.assertEqual(path.parent, Path(self.project["root"]))
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["project_id"], self.pid)
        self.assertEqual(len(data["stages"]), len(saved["timeline"]["stages"]))

    def test_builder_class_directly(self):
        builder = SharedProductionTimeline(self.studio)
        snap = builder.build(self.pid, request="a bed", kind="music")
        self.assertEqual([s["agent"] for s in snap["stages"]], ["music"])
        path = builder.save(self.pid, snap)
        self.assertTrue(Path(path).is_file())


class TestWebAndCliTimeline(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase7 Web/Cli Test")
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

    def test_web_endpoints(self):
        client = create_app(self.studio, api_token="").test_client()
        ok = client.get(f"/api/projects/{self.pid}/shared-timeline"
                        f"?request=make%20a%20short")
        self.assertEqual(ok.status_code, 200)
        body = ok.get_json()
        self.assertTrue(body["stages"])
        self.assertEqual(body["source"], "request")

        saved = client.post(f"/api/projects/{self.pid}/shared-timeline",
                            json={"request": "make a short"})
        self.assertEqual(saved.status_code, 201)
        self.assertTrue(Path(saved.get_json()["path"]).is_file())

        self.assertEqual(client.get(
            "/api/projects/prj_missing/shared-timeline").status_code, 404)
        self.assertEqual(client.get(
            f"/api/projects/{self.pid}/shared-timeline?kind=bogus").status_code, 400)

    def _run_main(self, argv):
        out = io.StringIO()
        with mock.patch("zero.cli._open",
                        side_effect=lambda: ZeroStudio.open(self.root_path)), \
                contextlib.redirect_stdout(out):
            code = cli_main(argv)
        return code, out.getvalue()

    def test_cli_shared_timeline_and_save(self):
        self.studio.close()
        code, out = self._run_main(["shared-timeline", self.pid])
        self.assertEqual(code, 0)
        self.assertIn(self.pid, out)
        self.assertIn('"stages"', out)

        code, out = self._run_main(
            ["shared-timeline", self.pid, "--request", "make a short", "--save"])
        self.assertEqual(code, 0)
        self.assertIn('"path"', out)

        self.studio = ZeroStudio.open(self.root_path)
        saved = Path(self.studio.projects.get(self.pid).root) / "production_timeline.json"
        self.assertTrue(saved.is_file())


if __name__ == "__main__":
    unittest.main()
