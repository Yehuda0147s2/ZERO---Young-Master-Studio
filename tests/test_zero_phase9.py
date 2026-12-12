"""Phase 9 regression tests: the Shorts pipeline preflight.

Covers spec defaults, required-check blockers on a fresh project (no
footage), scripted section timings and narration estimate, character check
severity toggling, duration validation, and CLI/web surfaces. Nothing is
rendered.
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
from zero.errors import NotFound, ValidationError
from zero.shorts_pipeline import ShortsPipeline
from zero.web import create_app

_DATA_DIR_VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
                  "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")

VALID_SCRIPT = {
    "sections": [
        {"role": "hook", "narration": "Stop scrolling. This saves your weekends."},
        {"role": "lockin", "narration": "In thirty seconds: plan, film, publish."},
        {"role": "body", "narration": "First, plan the whole video on paper today."},
        {"role": "rehook", "narration": "But step two is where money is saved."},
        {"role": "body", "narration": "Second, film with what you already own."},
        {"role": "closing", "narration": "That is the whole simple system."},
        {"role": "cta", "narration": "Grab the free weekend checklist tonight."},
    ]
}


class _EnvScrubTestCase(unittest.TestCase):
    def _scrub_env(self) -> None:
        self._saved_env = {k: os.environ.pop(k) for k in _DATA_DIR_VARS if k in os.environ}

    def _restore_env(self) -> None:
        os.environ.update(getattr(self, "_saved_env", {}))


class TestShortsPreflight(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase9 Shorts Test")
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

    def test_fresh_project_blocked_by_missing_footage(self):
        report = self.studio.shorts_preflight(self.pid, "make a short")
        self.assertEqual(report["spec"],
                         {"width": 1080, "height": 1920, "fps": 30,
                          "crf": 20, "preset": "medium", "crop": "center"})
        self.assertTrue(report["output_name"].endswith(".mp4"))
        self.assertIn("make-a-short", report["output_name"])
        checks = {c["check"]: c for c in report["checks"]}
        for name in ("ffmpeg", "ffprobe", "video_assets", "character", "contracts"):
            self.assertIn(name, checks)
        self.assertFalse(report["can_render"])
        self.assertTrue(report["blockers"])
        self.assertEqual(report["contract_problems"], [])
        self.assertEqual(report["totals"]["video_assets"], 0)

    def test_scripted_timing_and_estimate(self):
        report = self.studio.shorts_preflight(
            self.pid, "scripted", options={"script": VALID_SCRIPT})
        self.assertEqual([s["role"] for s in report["sections"]],
                         ["hook", "lockin", "body", "rehook", "body", "closing", "cta"])
        starts = [s["start"] for s in report["sections"]]
        self.assertEqual(starts, sorted(starts))
        self.assertGreater(report["totals"]["narration_est_seconds"], 0)
        self.assertEqual(report["sections"][0]["start"], 0.0)

    def test_duration_estimate_used_without_script(self):
        report = self.studio.shorts_preflight(self.pid, "timed", duration=42)
        self.assertEqual(report["totals"]["narration_est_seconds"], 42.0)

    def test_character_not_required_is_warning(self):
        report = self.studio.shorts_preflight(
            self.pid, "x", require_character=False)
        checks = {c["check"]: c for c in report["checks"]}
        self.assertEqual(checks["character"]["severity"], "warning")

    def test_invalid_inputs(self):
        with self.assertRaises(ValidationError):
            self.studio.shorts_preflight(self.pid, "   ")
        with self.assertRaises(ValidationError):
            self.studio.shorts_preflight(self.pid, "x", duration=0)
        with self.assertRaises(ValidationError):
            self.studio.shorts_preflight(self.pid, "x", duration="soon")
        with self.assertRaises(ValidationError):
            self.studio.shorts_preflight(self.pid, "x", duration=True)
        with self.assertRaises(NotFound):
            self.studio.shorts_preflight("prj_missing", "x")

    def test_class_directly(self):
        pipe = ShortsPipeline(self.studio)
        report = pipe.preflight(self.pid, "music bed short", duration=5)
        self.assertIn("music-bed-short", report["output_name"])


class TestWebAndCliPreflight(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase9 Web/Cli Test")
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

    def test_web_endpoint(self):
        client = create_app(self.studio, api_token="").test_client()
        ok = client.post(f"/api/projects/{self.pid}/shorts/preflight",
                         json={"request": "make a short"})
        self.assertEqual(ok.status_code, 200)
        self.assertIn("can_render", ok.get_json())
        self.assertEqual(client.post(
            f"/api/projects/{self.pid}/shorts/preflight",
            json={"request": "x", "duration": "soon"}).status_code, 400)
        self.assertEqual(client.post(
            f"/api/projects/{self.pid}/shorts/preflight",
            json={"request": "x", "require_character": "yes"}).status_code, 400)
        self.assertEqual(client.post(
            "/api/projects/prj_missing/shorts/preflight",
            json={"request": "x"}).status_code, 404)
        self.assertEqual(client.post(
            f"/api/projects/{self.pid}/shorts/preflight",
            json={"request": ""}).status_code, 400)

    def _run_main(self, argv):
        out = io.StringIO()
        with mock.patch("zero.cli._open",
                        side_effect=lambda: ZeroStudio.open(self.root_path)), \
                contextlib.redirect_stdout(out):
            code = cli_main(argv)
        return code, out.getvalue()

    def test_cli_preflight_exit_code(self):
        self.studio.close()
        code, out = self._run_main(
            ["shorts-preflight", self.pid, "make a short"])
        # Fresh project has no footage: preflight correctly refuses.
        self.assertEqual(code, 1)
        self.assertIn('"can_render": false', out)
        self.assertIn('"spec"', out)
        self.studio = ZeroStudio.open(self.root_path)


if __name__ == "__main__":
    unittest.main()
