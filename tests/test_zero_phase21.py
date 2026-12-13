"""Phase 21 regression tests: structured script for kind="education".

Education plans keep their lesson task (supplied points/sources/scene
timing) and gain a script task when the caller supplies a structured
``script``. The video agent already composes the two: scripted narration
wins for voiceover, captions and duration, education remains the fallback
and still supplies sources/structure. ``narration_text`` stays short-only.
"""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from zero.agents.contracts import validate_specs
from zero.app import ZeroStudio
from zero.core.media import ffmpeg_path
from zero.errors import ValidationError
from zero.orchestrator import ZeroOrchestrator
from zero.providers.base import FasterWhisperProvider, WindowsSapiProvider

SCRIPT = {
    "sections": [
        {"role": "hook",
         "narration": "Why does the sea climb the beach twice a day?",
         "onscreen": "Why tides happen"},
        {"role": "lockin",
         "narration": "In one minute: the Moon, gravity, and the bulge of water."},
        {"role": "body",
         "narration": "The Moon's gravity pulls Earth's ocean water toward it."},
        {"role": "rehook",
         "narration": "And the far side bulges too, which surprises everyone."},
        {"role": "body",
         "narration": "As Earth turns, coasts move through both bulges."},
        {"role": "closing",
         "narration": "Two bulges, two high tides, every single day."},
        {"role": "cta",
         "narration": "Comment TIDES for the one-page tides diagram.",
         "lead_magnet": {"offer": "One-page tides diagram", "keyword": "TIDES"}},
    ]
}

POINTS = ["Tides are caused mainly by the Moon's gravity."]
SOURCES = ["https://example.org/tides"]


def _tts_available() -> bool:
    return WindowsSapiProvider().status().available


def _stt_available() -> bool:
    return FasterWhisperProvider().status().available


def _make_clip(path: Path, seconds: int = 24) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc2=size=720x1280:rate=30:duration={seconds}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
        "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", str(path),
    ], check=True, timeout=180)
    return path


class TestEducationScriptPlan(unittest.TestCase):
    def setUp(self):
        self.orch = ZeroOrchestrator(object())

    def test_education_with_script_adds_script_task(self):
        _, specs, meta = self.orch.plan(
            "Lesson on tides", kind="education",
            options={"topic": "Why tides happen", "points": POINTS,
                     "sources": SOURCES, "scene_seconds": 3.0,
                     "script": SCRIPT})
        by_key = {s.key: s for s in specs}
        self.assertIn("education", by_key)
        self.assertIn("script", by_key)

        script_task = by_key["script"]
        self.assertEqual(script_task.agent, "script")
        self.assertEqual(script_task.params["kind"], "education")
        self.assertIn("scripted narration", script_task.name)
        normalised = script_task.params["script"]
        self.assertEqual(len(normalised["sections"]), 7)
        self.assertEqual(normalised["sections"][0]["role"], "hook")

        edu_task = by_key["education"]
        self.assertEqual(edu_task.params["points"], POINTS)
        self.assertEqual(edu_task.params["sources"], SOURCES)

        video_deps = set(by_key["video"].depends_on)
        self.assertTrue({"timeline", "education", "script"} <= video_deps)
        self.assertNotEqual(by_key["thumbnail"].depends_on, ("education",))
        self.assertIn("script", by_key["thumbnail"].depends_on)
        self.assertIn("education", by_key["thumbnail"].depends_on)

        self.assertEqual(validate_specs(specs), [])
        self.assertIn("script", meta["agents"])
        self.assertIn("education", meta["agents"])

    def test_education_without_script_unchanged(self):
        _, specs, _ = self.orch.plan(
            "Lesson on tides", kind="education",
            options={"points": POINTS, "sources": SOURCES})
        by_key = {s.key: s for s in specs}
        self.assertNotIn("script", by_key)
        self.assertNotIn("script", set(by_key["video"].depends_on))
        self.assertEqual(by_key["thumbnail"].depends_on, ("education",))
        self.assertEqual(validate_specs(specs), [])

    def test_narration_text_still_short_only(self):
        with self.assertRaises(ValidationError):
            self.orch.plan("Lesson on tides", kind="education",
                           options={"narration_text": "Spoken words."})

    def test_script_plus_narration_text_conflict_rejected(self):
        with self.assertRaises(ValidationError):
            self.orch.plan("Lesson on tides", kind="education",
                           options={"script": SCRIPT,
                                    "narration_text": "Spoken words."})

    def test_script_rejected_for_other_kinds(self):
        for kind in ("music", "architecture", "character", "custom"):
            with self.assertRaises(ValidationError):
                self.orch.plan("x", kind=kind, options={"script": SCRIPT})


@unittest.skipUnless(_tts_available() and _stt_available(),
                     "needs SAPI TTS and a cached faster-whisper model")
class TestScriptedEducationWorkflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root)
        self.project = self.studio.create_project("Scripted Lesson")

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_education_with_script_end_to_end(self):
        base = _make_clip(self.root / "source" / "base.mp4", seconds=24)
        self.studio.import_media(self.project["id"], str(base), license="owned")
        report = self.studio.run(
            self.project["id"], "Lesson on tides", kind="education",
            options={
                "topic": "Why tides happen",
                "points": POINTS,
                "sources": SOURCES,
                "scene_seconds": 3.0,
                "publish": False,
                "script": SCRIPT,
                "character_frames": 10,
                "character_quality": "draft",
                "video": {"title": "Why Tides Happen", "width": 540,
                          "height": 960, "palette": "creator_vivid"},
            },
            timeout=1200,
        )
        self.assertEqual(report["workflow"]["status"], "Completed",
                         f"{report.get('errors')}")
        tasks = {t["key"]: t for t in report["tasks"]}
        for key in ("education", "script", "video", "animation", "quality"):
            self.assertEqual(tasks[key]["status"], "Completed",
                             f"{key}: {tasks[key].get('error')}")

        edu = tasks["education"]["output"]
        self.assertEqual(edu["verification"]["facts_supplied_by_user"], 1)
        self.assertEqual(edu["verification"]["sources_linked"], 1)

        narration = tasks["script"]["output"]["narration"]
        self.assertEqual(len(narration["sections"]), 7)
        self.assertTrue(Path(narration["audio"]).is_file())

        video = tasks["video"]["output"]
        self.assertTrue(video["voiceover"])
        roles = [o["role"] for o in video["overlays"]]
        self.assertIn("hook", roles)
        self.assertIn("cta", roles)

        self.assertEqual(tasks["animation"]["output"]["presence"]["verdict"], "PASS")
        self.assertEqual(tasks["quality"]["output"]["verdict"], "PASS")


if __name__ == "__main__":
    unittest.main()
