"""Phase 10 regression tests: Music Studio planning and analysis.

Covers keyword style recommendation, duration/loop math, parameter
validation, real WAV measurement + provenance verification for a generated
bed, unverified-track reporting, project report inventory, and CLI/web
surfaces (including the data-dir path restriction on the web analyzer).
"""
from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from zero.app import ZeroStudio
from zero.cli import main as cli_main
from zero.errors import NotFound, ValidationError
from zero.music_planner import MusicPlanner
from zero.web import create_app

_DATA_DIR_VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
                  "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")


class _EnvScrubTestCase(unittest.TestCase):
    def _scrub_env(self) -> None:
        self._saved_env = {k: os.environ.pop(k) for k in _DATA_DIR_VARS if k in os.environ}

    def _restore_env(self) -> None:
        os.environ.update(getattr(self, "_saved_env", {}))


class TestMusicPlan(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase10 Music Test")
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

    def test_keyword_recommendations(self):
        calm = self.studio.music_plan("a calm lofi bed for studying")
        self.assertEqual(calm["style"], "lofi")
        self.assertEqual(calm["bpm"], 78)
        self.assertIn("calm", calm["matched_keywords"])
        hype = self.studio.music_plan("high energy workout drive")
        self.assertEqual(hype["style"], "driving")
        self.assertEqual(hype["bpm"], 118)
        default = self.studio.music_plan("background music please")
        self.assertEqual(default["style"], "cinematic")
        self.assertEqual(default["bpm"], 92)

    def test_duration_math(self):
        plan = self.studio.music_plan(bpm=120, bars=4)
        self.assertEqual(plan["bar_seconds"], 2.0)
        self.assertEqual(plan["duration_est_seconds"], 8.0)
        targeted = self.studio.music_plan(bpm=120, target_seconds=30)
        self.assertEqual(targeted["bars"], 15)
        self.assertEqual(targeted["duration_est_seconds"], 30.0)
        self.assertEqual(targeted["loops_to_cover_target"], 1)
        looped = self.studio.music_plan(bpm=120, bars=2, target_seconds=20)
        self.assertEqual(looped["loops_to_cover_target"], 5)

    def test_validation(self):
        with self.assertRaises(ValidationError):
            self.studio.music_plan(bpm=500)
        with self.assertRaises(ValidationError):
            self.studio.music_plan(bpm="fast")
        with self.assertRaises(ValidationError):
            self.studio.music_plan(bars=0)
        with self.assertRaises(ValidationError):
            self.studio.music_plan(style="metal")
        with self.assertRaises(ValidationError):
            self.studio.music_plan(key="Z")
        with self.assertRaises(ValidationError):
            self.studio.music_plan(mode="dorian")
        with self.assertRaises(ValidationError):
            self.studio.music_plan(target_seconds=0)

    def test_styles_catalog(self):
        planner = MusicPlanner(self.studio)
        styles = {s["style"] for s in planner.styles()}
        self.assertEqual(styles, {"cinematic", "lofi", "driving"})


class TestMusicAnalysis(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase10 Analysis Test")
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

    def _generated_bed(self) -> Path:
        studio = self.studio.studios.get("music")
        manifest = studio.create(self.pid, bpm=120, bars=2, name="test_bed")
        return Path(manifest["path"])

    def test_generated_bed_verified(self):
        path = self._generated_bed()
        report = self.studio.music_track(path)
        self.assertTrue(report["verified"])
        self.assertTrue(report["ready"])
        self.assertEqual(report["channels"], 2)
        self.assertAlmostEqual(report["duration_seconds"], 4.0, places=1)
        self.assertAlmostEqual(report["peak_dbfs"], -1.0, delta=0.6)

    def test_unverified_silent_wav(self):
        path = Path(self.studio.config.data_dir) / "bare.wav"
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(2)
            handle.setsampwidth(2)
            handle.setframerate(44100)
            handle.writeframes(b"\x00\x00" * 2 * 4410)
        report = self.studio.music_track(path)
        self.assertFalse(report["verified"])
        self.assertFalse(report["ready"])
        self.assertTrue(any("provenance" in p for p in report["problems"]))

    def test_missing_file(self):
        with self.assertRaises(NotFound):
            self.studio.music_track("does-not-exist.wav")

    def test_project_report(self):
        path = self._generated_bed()
        report = self.studio.music_project_report(self.pid)
        self.assertEqual(report["summary"]["count"], 1)
        self.assertEqual(report["summary"]["verified"], 1)
        self.assertEqual(report["tracks"][0]["path"], str(path))
        with self.assertRaises(NotFound):
            self.studio.music_project_report("prj_missing")


class TestWebAndCliMusic(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase10 Web/Cli Test")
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
        ok = client.post("/api/music/plan", json={"request": "calm study bed"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.get_json()["style"], "lofi")
        self.assertEqual(client.post("/api/music/plan",
                                     json={"style": "metal"}).status_code, 400)
        self.assertEqual(client.post("/api/music/plan",
                                     json={"bpm": "fast"}).status_code, 400)

        studio = self.studio.studios.get("music")
        manifest = studio.create(self.pid, bpm=120, bars=1, name="web_bed")
        track = client.get("/api/music/track", query_string={"path": manifest["path"]})
        self.assertEqual(track.status_code, 200)
        self.assertTrue(track.get_json()["verified"])
        outside = client.get("/api/music/track",
                             query_string={"path": "C:/Windows/media/tada.wav"})
        self.assertEqual(outside.status_code, 400)

        report = client.get(f"/api/projects/{self.pid}/music/report")
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report.get_json()["summary"]["count"], 1)

    def _run_main(self, argv):
        out = io.StringIO()
        with mock.patch("zero.cli._open",
                        side_effect=lambda: ZeroStudio.open(self.root_path)), \
                contextlib.redirect_stdout(out):
            code = cli_main(argv)
        return code, out.getvalue()

    def test_cli_music_commands(self):
        studio = ZeroStudio.open(self.root_path)
        manifest = studio.studios.get("music").create(
            self.pid, bpm=120, bars=1, name="cli_bed")
        studio.close()
        code, out = self._run_main(["music-plan", "calm bed", "--target", "30"])
        self.assertEqual(code, 0)
        self.assertIn('"style": "lofi"', out)
        code, out = self._run_main(["music-analyze", manifest["path"]])
        self.assertEqual(code, 0)
        self.assertIn('"verified": true', out)
        self.studio = ZeroStudio.open(self.root_path)


if __name__ == "__main__":
    unittest.main()
