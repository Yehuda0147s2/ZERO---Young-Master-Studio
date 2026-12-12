"""Phase 8 regression tests: Young Master character intelligence.

Covers default-spec analysis, project-defined specs (palette/preset/motion
classification), placement fit/caption safety, role pose plans, small-frame
problems, and CLI/web surfaces. Read-only: nothing is rendered.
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
from zero.character import CharacterSpec
from zero.character_intelligence import CharacterIntelligence, _preset_name
from zero.cli import main as cli_main
from zero.compositor import default_region
from zero.errors import NotFound, ValidationError
from zero.web import create_app

_DATA_DIR_VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
                  "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")


class _EnvScrubTestCase(unittest.TestCase):
    def _scrub_env(self) -> None:
        self._saved_env = {k: os.environ.pop(k) for k in _DATA_DIR_VARS if k in os.environ}

    def _restore_env(self) -> None:
        os.environ.update(getattr(self, "_saved_env", {}))


class TestPresetDetection(unittest.TestCase):
    def test_default_spec_is_final(self):
        self.assertEqual(_preset_name(CharacterSpec()), "final")

    def test_draft_preset_detected(self):
        from zero.character import quality_spec

        self.assertEqual(_preset_name(quality_spec(CharacterSpec(), "draft")), "draft")

    def test_custom_preset_detected(self):
        spec = CharacterSpec(stride=0.9, supersample=3)
        self.assertEqual(_preset_name(spec), "custom")


class TestCharacterIntelligence(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase8 Character Test")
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

    def test_default_analysis(self):
        report = self.studio.character_intelligence()
        self.assertEqual(report["brand"], "Young Master")
        self.assertFalse(report["defined"])
        self.assertEqual(report["quality"]["preset"], "final")
        self.assertGreater(report["triangles"], 0)
        self.assertEqual(report["sprite"]["size"], [540, 960])
        self.assertEqual(report["motion"]["stride_class"], "standard")
        self.assertTrue(report["placement"]["fits"])
        self.assertTrue(report["placement"]["caption_safe"])
        self.assertTrue(report["ready"])
        x, y, w, h = default_region(1080, 1920, (540, 960))
        self.assertEqual(report["placement"]["region"],
                         {"x": x, "y": y, "width": w, "height": h})
        self.assertIn("#ce2c5c", report["spec"]["colors"].values())

    def test_undefined_project_uses_defaults(self):
        report = self.studio.character_intelligence(self.pid)
        self.assertFalse(report["defined"])
        self.assertTrue(any(s["area"] == "spec" for s in report["suggestions"]))

    def test_defined_project_spec_reflected(self):
        char = self.studio.studios.get("character")
        char.define(self.pid, jacket=(10, 20, 30), stride=0.0)
        report = self.studio.character_intelligence(self.pid)
        self.assertTrue(report["defined"])
        self.assertEqual(report["spec"]["colors"]["jacket"], "#0a141e")
        self.assertEqual(report["motion"]["stride_class"], "static")
        self.assertTrue(any("stride is zero" in s["message"]
                            for s in report["suggestions"]))

    def test_motion_classes(self):
        char = self.studio.studios.get("character")
        char.define(self.pid, stride=0.8, bob=0.05)
        report = self.studio.character_intelligence(self.pid)
        self.assertEqual(report["motion"]["stride_class"], "energetic")
        self.assertEqual(report["motion"]["bob_class"], "bouncy")

    def test_pose_plan_roles(self):
        report = self.studio.character_intelligence(
            roles=["hook", {"role": "body"}, "cta", "mystery"])
        plan = {p["role"]: p for p in report["pose_plan"]}
        self.assertEqual(plan["hook"]["phase"], 0.0)
        self.assertIsNone(plan["body"]["phase"])
        self.assertEqual(plan["cta"]["phase"], 1.0)
        self.assertIn("suggestion", plan["mystery"])

    def test_small_frame_reports_problem(self):
        report = self.studio.character_intelligence(width=320, height=480)
        self.assertFalse(report["placement"]["fits"])
        self.assertFalse(report["ready"])
        self.assertTrue(report["problems"])

    def test_invalid_dimensions_and_project(self):
        with self.assertRaises(ValidationError):
            self.studio.character_intelligence(width=10)
        with self.assertRaises(NotFound):
            self.studio.character_intelligence("prj_missing")

    def test_class_directly(self):
        intel = CharacterIntelligence(self.studio)
        report = intel.analyze(self.pid, roles=["hook"])
        self.assertEqual(report["pose_plan"][0]["role"], "hook")


class TestWebAndCliIntelligence(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase8 Web/Cli Test")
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
        ok = client.get(f"/api/projects/{self.pid}/character-intelligence"
                        f"?roles=hook,body,cta")
        self.assertEqual(ok.status_code, 200)
        body = ok.get_json()
        self.assertEqual([p["role"] for p in body["pose_plan"]],
                         ["hook", "body", "cta"])
        self.assertEqual(client.get(
            "/api/projects/prj_missing/character-intelligence").status_code, 404)
        self.assertEqual(client.get(
            f"/api/projects/{self.pid}/character-intelligence?width=abc").status_code, 400)
        self.assertEqual(client.get(
            f"/api/projects/{self.pid}/character-intelligence?width=10").status_code, 400)

    def _run_main(self, argv):
        out = io.StringIO()
        with mock.patch("zero.cli._open",
                        side_effect=lambda: ZeroStudio.open(self.root_path)), \
                contextlib.redirect_stdout(out):
            code = cli_main(argv)
        return code, out.getvalue()

    def test_cli_character_intelligence(self):
        self.studio.close()
        code, out = self._run_main(
            ["character-intelligence", "--project", self.pid,
             "--roles", "hook,cta"])
        self.assertEqual(code, 0)
        self.assertIn('"brand": "Young Master"', out)
        self.assertIn('"hook"', out)

        code, out = self._run_main(["character-intelligence"])
        self.assertEqual(code, 0)
        self.assertIn('"defined": false', out)
        self.studio = ZeroStudio.open(self.root_path)


if __name__ == "__main__":
    unittest.main()
