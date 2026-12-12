"""Tutorial command + asset-verification partition tests.

The tutorial video itself is produced by ``studio.py tutorial``; these tests
pin the wiring (narration script, CLI command, run options) without rendering
a full tutorial, plus the ``assets --verify`` fix that stops studio-generated
files (music beds, character pose sheets) being reported as orphans.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from zero.app import TUTORIAL_NARRATION, ZeroStudio
from zero.cli import build_parser
from zero.core.media import probe


class TestTutorialScript(unittest.TestCase):
    def test_narration_script_is_speakable_and_truthful(self):
        words = TUTORIAL_NARRATION.split()
        self.assertGreaterEqual(len(words), 40)
        self.assertLessEqual(len(words), 90)
        self.assertIn("Zero", TUTORIAL_NARRATION)
        self.assertIn("approval", TUTORIAL_NARRATION.lower())
        # No placeholder text may reach the spoken track.
        self.assertNotIn("[", TUTORIAL_NARRATION)
        self.assertNotIn("TODO", TUTORIAL_NARRATION)


class TestTutorialWiring(unittest.TestCase):
    def test_cli_has_tutorial_command(self):
        args = build_parser().parse_args(["tutorial"])
        self.assertEqual(args.command, "tutorial")

    def test_create_tutorial_runs_narrated_short_without_publishing(self):
        studio = object.__new__(ZeroStudio)
        calls: dict = {}

        def fake_run(project_id, request, *, kind, options, timeout):
            calls.update(project_id=project_id, request=request, kind=kind,
                         options=options, timeout=timeout)
            return {"workflow": {"id": "wfl_tut", "status": "Completed"},
                    "tasks": [], "errors": []}

        studio._tutorial_project = lambda: {"id": "prj_tut", "name": "ZERO Tutorial"}  # type: ignore[method-assign]
        studio.run = fake_run  # type: ignore[method-assign]

        report = studio.create_tutorial()
        self.assertEqual(report["workflow"]["status"], "Completed")
        self.assertEqual(calls["kind"], "short")
        roles = [s["role"] for s in calls["options"]["script"]["sections"]]
        self.assertEqual(roles, ["hook", "lockin", "body", "rehook",
                                 "body", "closing", "cta"])
        joined = " ".join(s["narration"] for s in calls["options"]["script"]["sections"])
        self.assertEqual(joined, TUTORIAL_NARRATION)
        self.assertFalse(calls["options"]["publish"])
        self.assertEqual(calls["options"]["video"]["category"], "TUTORIAL")
        self.assertEqual(calls["options"]["video"]["background"]["recipe"], "shapes")

    def test_tutorial_background_generates_readable_video(self):
        from zero.framecheck import bars, sample_frames

        path = ZeroStudio._make_tutorial_background(seconds=2)
        try:
            self.assertTrue(path.is_file())
            info = probe(path)
            self.assertTrue(info["ok"] and info["has_video"], info)
            self.assertLess(info["duration"], 4.0)
            # The backdrop must never look like letterbox bars to the gate.
            for _, frame in sample_frames(path, 3):
                edges = bars(frame)
                self.assertFalse(edges["letterbox"] or edges["pillarbox"], edges)
        finally:
            path.unlink(missing_ok=True)


class TestAssetVerifyPartition(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.studio = ZeroStudio.open(Path(self.tmp.name))
        self.project = self.studio.create_project("Verify Partition")

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_generated_files_are_not_orphans(self):
        root = Path(self.studio.projects.get(self.project["id"]).root)
        music_bed = root / "assets" / "music" / "bed.wav"
        pose = root / "assets" / "character" / "young-master" / "pose_000.png"
        stray = root / "assets" / "video" / "dropped-in.mp4"
        for path, data in ((music_bed, b"RIFFfake"), (pose, b"\x89PNGfake"), (stray, b"fake")):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

        report = self.studio.verify_assets(self.project["id"])
        orphan_names = [Path(p).name for p in report["orphaned_files"]]
        generated_names = [Path(p).name for p in report["generated_files"]]
        self.assertEqual(orphan_names, ["dropped-in.mp4"])
        self.assertEqual(sorted(generated_names), ["bed.wav", "pose_000.png"])
        self.assertEqual(report["generated_count"], 2)
        self.assertTrue(report["ok"])


if __name__ == "__main__":
    unittest.main()
