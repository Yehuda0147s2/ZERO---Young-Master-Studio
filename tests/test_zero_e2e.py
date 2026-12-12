"""End-to-end acceptance tests driving the real orchestrator + workflow engine.

*-E style: a full "short" pipeline (script -> timeline -> character -> music ->
video -> animation -> thumbnail -> quality) with real FFmpeg renders, and the
character-presence validator run against the exported pixels.
"""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from zero.app import ZeroStudio
from zero.core.media import ffmpeg_path


def _make_base_clip(path: Path, seconds: int = 3) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc2=size=720x1280:rate=30:duration={seconds}",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=%d" % seconds,
        "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", str(path),
    ], check=True, timeout=180)
    return path


class TestEndToEndShort(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root)
        self.project = self.studio.create_project("E2E Short")

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_short_pipeline_completes_with_character_in_export(self):
        base = _make_base_clip(self.root / "source" / "base.mp4", seconds=3)
        asset = self.studio.import_media(self.project["id"], str(base), license="owned")
        self.assertTrue(Path(asset["path"]).is_file())

        report = self.studio.run(
            self.project["id"],
            "A three second test short",
            kind="short",
            options={
                "duration": 3,
                "publish": False,  # avoid the human-approval gate in CI-style runs
                "video": {
                    "title": "ZERO E2E",
                    "captions": [[0.2, 2.4, "ZERO end to end test"]],
                },
                "character_frames": 30,
            },
            timeout=1200,
        )
        wf = report["workflow"]
        self.assertEqual(wf["status"], "Completed", f"workflow ended {wf['status']}: {report.get('errors')}")
        tasks = {t["key"]: t for t in report["tasks"]}
        for key in ("script", "timeline", "character", "music", "video",
                    "animation", "thumbnail", "quality"):
            self.assertEqual(tasks[key]["status"], "Completed", f"{key}: {tasks[key].get('error')}")
        # The animation output must exist and carry the character.
        anim_video = tasks["animation"]["output"]["video"]
        self.assertTrue(Path(anim_video).is_file())
        presence = tasks["animation"]["output"]["presence"]
        self.assertEqual(presence["verdict"], "PASS")
        # Quality gate passed (it raises otherwise, failing the workflow).
        quality = tasks["quality"]["output"]
        self.assertEqual(quality["verdict"], "PASS")


if __name__ == "__main__":
    unittest.main()
