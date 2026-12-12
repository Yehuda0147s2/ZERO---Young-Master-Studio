"""Phase 12 regression tests: 3D & Architecture scene planning.

Covers gallery-scene description, malformed-object/dimension problems,
render-plan math and validation, saved-architecture audit against a real
tiny Architecture Studio build, and CLI/web surfaces. Planning renders
nothing; the one build uses minimal frames/size.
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
from zero.scene3d import gallery_scene
from zero.scene_planner import ScenePlanner
from zero.web import create_app

_DATA_DIR_VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
                  "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")


class _EnvScrubTestCase(unittest.TestCase):
    def _scrub_env(self) -> None:
        self._saved_env = {k: os.environ.pop(k) for k in _DATA_DIR_VARS if k in os.environ}

    def _restore_env(self) -> None:
        os.environ.update(getattr(self, "_saved_env", {}))


class TestSceneDescribe(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase12 Scene Test")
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

    def test_default_gallery_describes_ready(self):
        report = self.studio.architecture_scene()
        self.assertTrue(report["ready"], report)
        self.assertEqual(report["scene"]["name"], "Studio Gallery")
        self.assertGreater(report["scene"]["object_count"], 10)
        self.assertGreater(report["scene"]["emissive_objects"], 0)
        self.assertGreater(report["triangles"], 0)
        self.assertEqual(report["triangles"] % 12, 0)  # boxes: 12 tris each
        self.assertIn("eye", report["camera"])

    def test_empty_spec_falls_back_to_gallery_with_note(self):
        report = self.studio.architecture_scene({"name": "Empty Room"})
        self.assertTrue(report["ready"])
        self.assertTrue(report["notes"])
        self.assertEqual(report["scene"]["name"], "Empty Room")

    def test_malformed_object_reported(self):
        spec = gallery_scene().to_dict()
        spec["objects"] = [{"center": [0, 0, 0]}]  # missing size/color
        report = self.studio.architecture_scene(spec)
        self.assertFalse(report["ready"])
        self.assertTrue(any("'size'" in p or "'color'" in p
                            for p in report["problems"]))

    def test_nonpositive_dimensions_reported(self):
        report = self.studio.architecture_scene({"height": -1})
        self.assertFalse(report["ready"])
        self.assertTrue(any("height" in p for p in report["problems"]))

    def test_non_dict_spec_rejected(self):
        with self.assertRaises(ValidationError):
            self.studio.architecture_scene(["not", "a", "dict"])


class TestRenderPlan(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase12 Plan Test")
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

    def test_plan_math(self):
        plan = self.studio.architecture_render_plan(frames=48, fps=24)
        self.assertEqual(plan["render"]["seconds"], 2.0)
        self.assertEqual(plan["render"]["triangle_frames"],
                         plan["triangles"] * 48)
        self.assertEqual(plan["render"]["preview_frame"], "scene_0000.png")

    def test_high_cost_warns(self):
        plan = self.studio.architecture_render_plan(frames=900, fps=24)
        self.assertTrue(any("render cost" in w for w in plan["warnings"]))

    def test_validation(self):
        for kwargs in ({"frames": 0}, {"frames": 901}, {"width": 10},
                       {"height": "tall"}, {"fps": 0}, {"fps": True}):
            with self.assertRaises(ValidationError):
                self.studio.architecture_render_plan(**kwargs)

    def test_planner_class_directly(self):
        planner = ScenePlanner(self.studio)
        self.assertTrue(planner.describe()["ready"])
        with self.assertRaises(ValidationError):
            ScenePlanner().analyze_project(self.pid)


class TestArchitectureAudit(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase12 Audit Test")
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

    def test_saved_build_audit(self):
        arch = self.studio.studios.get("architecture")
        doc = arch.build(self.pid, frames=2, width=64, height=36)
        report = self.studio.architecture_analysis(self.pid)
        self.assertTrue(report["ready"], report)
        self.assertEqual(report["saved"]["triangles"], doc["triangles"])
        self.assertEqual(report["saved"]["frames"], 2)
        self.assertFalse(report["saved"]["has_video"])

    def test_missing_architecture_doc(self):
        with self.assertRaises(NotFound):
            self.studio.architecture_analysis(self.pid)


class TestWebAndCliArchitecture(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase12 Web/Cli Test")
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
        ok = client.post("/api/architecture/plan", json={"frames": 24, "fps": 24})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.get_json()["render"]["seconds"], 1.0)
        self.assertEqual(client.post("/api/architecture/plan",
                                     json={"frames": "many"}).status_code, 400)
        self.assertEqual(client.post("/api/architecture/plan",
                                     json={"spec": [1, 2]}).status_code, 400)
        self.assertEqual(client.get(
            f"/api/projects/{self.pid}/architecture").status_code, 404)

        self.studio.studios.get("architecture").build(
            self.pid, frames=2, width=64, height=36)
        saved = client.get(f"/api/projects/{self.pid}/architecture")
        self.assertEqual(saved.status_code, 200)
        self.assertTrue(saved.get_json()["ready"])

    def _run_main(self, argv):
        out = io.StringIO()
        with mock.patch("zero.cli._open",
                        side_effect=lambda: ZeroStudio.open(self.root_path)), \
                contextlib.redirect_stdout(out):
            code = cli_main(argv)
        return code, out.getvalue()

    def test_cli_scene_commands(self):
        self.studio.studios.get("architecture").build(
            self.pid, frames=2, width=64, height=36)
        self.studio.close()
        code, out = self._run_main(["scene-plan", "--frames", "24"])
        self.assertEqual(code, 0)
        self.assertIn('"triangles"', out)
        code, out = self._run_main(["architecture-analyze", self.pid])
        self.assertEqual(code, 0)
        self.assertIn('"ready": true', out)
        self.studio = ZeroStudio.open(self.root_path)


if __name__ == "__main__":
    unittest.main()
