"""Phase 18 regression tests: cpp-3d-styles port + render backends.

Covers the opt-in ``wet_night`` / ``wet_enamel`` character presets
(adapted from petergpt/cpp-3d-styles recipes 503 and
examples/wet-enamel via the Code to Video (C++) skill workflow):
defaults stay byte-identical, styled renders are deterministic and
distinct, the presence-validator regeneration contract holds (same
spec in -> identical pixels out), the ``wet_night`` palette never
looks like letterbox bars, and the native/C++/Vork backend detection
is honest. No network, no installs: detection reads PATH/GPU only.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from zero.app import ZeroStudio
from zero.character import CharacterSpec, quality_spec, render_pose
from zero.character_intelligence import _preset_name
from zero.cli import COMMANDS, main as cli_main
from zero.framecheck import bars
from zero.render3d import Renderer, box
from zero.render_backends import render_backend_status, video_styles
from zero.backgrounds import generate_background
from zero.theming import PALETTES, get_palette
from zero.web import create_app

_DATA_DIR_VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
                  "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")

# Captured with the style-finish defaults (specular_power=24,
# rim_color=(120,130,150), wear=0): any future change to the default
# shading path must update these deliberately, not silently.
_HASHES = {"final": "3edbeade263f8c43"}


def _pose_hash(quality: str) -> str:
    img = render_pose(quality_spec(CharacterSpec(), quality), 0, 30)
    return hashlib.sha256(img.tobytes()).hexdigest()[:16]


class TestStylePresets(unittest.TestCase):
    def test_presets_registered_and_defaults_unchanged(self):
        spec = CharacterSpec()
        final = quality_spec(spec, "final")
        self.assertEqual(final.to_dict(), spec.to_dict())
        for name in ("wet_night", "wet_enamel"):
            self.assertIn(name, {"draft", "final", "wet_night", "wet_enamel"})
            styled = quality_spec(spec, name)
            self.assertEqual(styled.supersample, 2)
            self.assertTrue(styled.smooth_shading)
            self.assertGreater(styled.wear, 0.0)
            self.assertGreater(styled.specular_power, 24.0)
            self.assertEqual(_preset_name(styled), name)
        self.assertEqual(_preset_name(final), "final")

    def test_character_kind_plan_carries_quality_option(self):
        # Regression: the kind="character" plan branch used to drop
        # character_quality, so `--kind character` silently rendered
        # "final" whatever preset the user asked for.
        from zero.core.config import ZeroConfig
        from zero.orchestrator import ZeroOrchestrator
        from zero.providers import ZeroModelManager

        with tempfile.TemporaryDirectory() as tmp:
            orch = ZeroOrchestrator(
                ZeroModelManager(ZeroConfig.load(Path(tmp))))
            self._assert_character_plan(orch)

    def _assert_character_plan(self, orch) -> None:
        _, specs, _ = orch.plan("hero", kind="character",
                                options={"character_quality": "wet_night"})
        self.assertEqual(specs[0].params["quality"], "wet_night")
        _, specs, _ = orch.plan("hero", kind="character")
        self.assertEqual(specs[0].params["quality"], "final")

    def test_unknown_quality_lists_all_choices(self):
        with self.assertRaises(ValueError) as ctx:
            quality_spec(CharacterSpec(), "neon")
        message = str(ctx.exception)
        for name in ("draft", "final", "wet_night", "wet_enamel"):
            self.assertIn(name, message)

    def test_rim_color_json_round_trip_normalises(self):
        styled = quality_spec(CharacterSpec(), "wet_night")
        data = styled.to_dict()
        data["rim_color"] = list(data["rim_color"])  # as JSON would
        restored = CharacterSpec.from_dict(data)
        self.assertEqual(restored.rim_color, styled.rim_color)
        self.assertEqual(_preset_name(restored), "wet_night")

    def test_styled_renders_deterministic_distinct_and_default_pinned(self):
        hashes = {q: _pose_hash(q) for q in ("final", "wet_night", "wet_enamel")}
        self.assertEqual(hashes["final"], _HASHES["final"])
        self.assertNotEqual(hashes["wet_night"], hashes["final"])
        self.assertNotEqual(hashes["wet_enamel"], hashes["final"])
        self.assertNotEqual(hashes["wet_night"], hashes["wet_enamel"])
        # Validator contract: regenerating with the same spec must
        # reproduce the exact pixels a composite would be checked
        # against, for styled presets as well as final.
        for quality in ("wet_night", "wet_enamel"):
            spec = quality_spec(CharacterSpec(), quality)
            first = render_pose(spec, 3, 30)
            second = render_pose(spec, 3, 30)
            self.assertTrue(np.array_equal(first, second), quality)
            self.assertGreater(float(first[..., 3].max()), 0.0, quality)

    def test_flat_renderer_baseline_unchanged(self):
        mesh = box((0, 0, 0), (1.2, 1.6, 1.2), (200, 60, 90))
        img = Renderer(120, 120).render(mesh)
        self.assertEqual(hashlib.sha256(img.tobytes()).hexdigest()[:16],
                         "e6724fa18e44310e")
        self.assertEqual(int(img.sum()), 1380851)

    def test_styled_presence_validator_pass_and_fail(self):
        # The hard rule end-to-end with a styled preset: overlay a
        # wet_night sprite sheet onto a clip, reopen the export and
        # pixel-compare (must PASS); the same manifest against the
        # un-composited source must FAIL.
        import shutil as _sh
        import subprocess

        from zero.character import write_sprite_sheet
        from zero.compositor import overlay_character, validate_character_presence
        from zero.core.media import ffmpeg_path as ff

        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s)
            spec = quality_spec(CharacterSpec(), "wet_night")
            write_sprite_sheet(spec, tmp / "sprites", frames=30,
                               width=180, height=320)
            base = tmp / "base.mp4"
            subprocess.run([
                ff(), "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:duration=1",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30",
                "-pix_fmt", "yuv420p", str(base),
            ], check=True, timeout=120)
            out = tmp / "styled.mp4"
            overlay_character(base, tmp / "sprites", out, fps=30)
            result = validate_character_presence(out, samples=4)
            self.assertTrue(
                result["passed"],
                f"styled export must verify, got worst={result['worst_match']}")
            neg_dir = tmp / "neg"
            neg_dir.mkdir()
            _sh.copy(base, neg_dir / out.name)
            _sh.copy(tmp / "character_overlay.json",
                     neg_dir / "character_overlay.json")
            neg = validate_character_presence(neg_dir / out.name, samples=4)
            self.assertFalse(neg["passed"])

    def test_renderer_style_validation(self):
        with self.assertRaises(ValueError):
            Renderer(10, 10, specular_power=0)
        with self.assertRaises(ValueError):
            Renderer(10, 10, wear=1.5)
        with self.assertRaises(ValueError):
            Renderer(10, 10, rim_color=(10, 20))  # type: ignore[arg-type]


class TestWetNightPalette(unittest.TestCase):
    def test_palette_registered(self):
        self.assertIn("wet_night", PALETTES)
        palette = get_palette("wet_night")
        self.assertEqual(palette["name"], "wet_night")
        self.assertEqual(palette["accent_rgb"], (255, 209, 102))
        self.assertEqual(palette["glow_rgb"], (56, 225, 198))

    def test_backgrounds_never_look_like_bars(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for recipe in ("gradient", "shapes"):
                bg = generate_background(
                    root / f"bg_wet_{recipe}.png", palette="wet_night",
                    recipe=recipe, width=360, height=640, seed=3)
                image = np.asarray(Image.open(bg["path"]).convert("RGB"))
                edges = bars(image)
                self.assertFalse(edges["letterbox"] or edges["pillarbox"],
                                 (recipe, edges))


class TestRenderBackends(unittest.TestCase):
    def test_honest_detection_matches_path(self):
        status = render_backend_status()
        by_id = {b["id"]: b for b in status["backends"]}
        self.assertEqual(set(by_id),
                         {"native_python", "cpp_3d_styles", "vork"})
        self.assertTrue(by_id["native_python"]["available"])
        self.assertEqual(status["recommended"], "native_python")
        self.assertIn("native_python", status["available"])
        # C++ availability must mirror the real PATH, never a claim.
        has_compiler = any(shutil.which(t) for t in ("cl", "g++", "clang++", "c++"))
        self.assertEqual(by_id["cpp_3d_styles"]["available"], has_compiler)
        # Vork needs the binary; on Windows also an NVIDIA GPU.
        self.assertEqual(by_id["vork"]["available"],
                         bool(by_id["vork"]["path"]) and
                         (by_id["vork"]["nvidia_gpu_present"] or
                          status["platform"] != "Windows"))
        # The check itself must not pretend installs happened.
        self.assertTrue(any("Nothing is installed" in n for n in status["notes"]))

    def test_style_catalogue(self):
        catalogue = video_styles()
        ids = {s["id"] for s in catalogue["styles"]}
        self.assertEqual(ids, {"wet_night", "wet_enamel"})
        for style in catalogue["styles"]:
            self.assertTrue(style["available"])
            self.assertIn("cpp-3d-styles", style["source"])
            self.assertTrue(style["technique"])
        self.assertIn("wet_night", catalogue["presets"])


class _EnvScrubTestCase(unittest.TestCase):
    def _scrub_env(self) -> None:
        self._saved_env = {k: os.environ.pop(k) for k in _DATA_DIR_VARS if k in os.environ}

    def _restore_env(self) -> None:
        os.environ.update(getattr(self, "_saved_env", {}))


class TestBackendSurfaces(_EnvScrubTestCase):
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

    def test_studio_surfaces(self):
        status = self.studio.render_backends()
        self.assertEqual(status["recommended"], "native_python")
        styles = self.studio.video_styles()
        self.assertEqual({s["id"] for s in styles["styles"]},
                         {"wet_night", "wet_enamel"})

    def test_web_endpoints(self):
        client = create_app(self.studio, api_token="").test_client()
        ok = client.get("/api/render-backends")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.get_json()["recommended"], "native_python")
        styles = client.get("/api/video-styles")
        self.assertEqual(styles.status_code, 200)
        self.assertIn("styles", styles.get_json())

    def _run_main(self, argv):
        out = io.StringIO()
        with mock.patch("zero.cli._open",
                        side_effect=lambda: ZeroStudio.open(self.root_path)), \
                contextlib.redirect_stdout(out):
            code = cli_main(argv)
        return code, out.getvalue()

    def test_cli_commands_registered_and_work(self):
        self.assertIn("render-backends", COMMANDS)
        self.assertIn("video-styles", COMMANDS)
        self.studio.close()
        code, out = self._run_main(["render-backends"])
        self.assertEqual(code, 0)
        self.assertIn('"native_python"', out)
        code, out = self._run_main(["video-styles"])
        self.assertEqual(code, 0)
        self.assertIn('"wet_night"', out)
        self.studio = ZeroStudio.open(self.root_path)


class TestApprovalGateCli(_EnvScrubTestCase):
    """Regression: CLI approve must not strand the resumed workflow.

    approve() restarts the runner on a daemon thread; the CLI used to
    print the Pending task and exit, closing the DB under the thread.
    The handler now waits for the workflow to settle before returning.
    """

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

    def test_cli_approve_runs_gated_task_to_completion(self):
        project = self.studio.create_project("Approval Gate Check")
        wid = self.studio.submit(
            project["id"], "gated music", kind="custom",
            options={"tasks": [{
                "key": "gate", "agent": "music", "name": "Gated music bed",
                "requires_approval": True,
                "params": {"bars": 1, "bpm": 120},
            }]})
        self.assertTrue(self.studio.engine.wait(wid, timeout=30))
        tasks = {t.key: t for t in self.studio.engine.tasks(wid)}
        self.assertIn("WaitingForApproval", str(tasks["gate"].status))
        task_id = tasks["gate"].id

        self.studio.close()
        out = io.StringIO()
        with mock.patch("zero.cli._open",
                        side_effect=lambda: ZeroStudio.open(self.root_path)), \
                contextlib.redirect_stdout(out):
            code = cli_main(["approve", task_id])
        self.assertEqual(code, 0)
        self.assertIn('"status": "Completed"', out.getvalue())

        self.studio = ZeroStudio.open(self.root_path)
        report = self.studio.workflow(wid)
        self.assertEqual(report["workflow"]["status"], "Completed")


if __name__ == "__main__":
    unittest.main()
