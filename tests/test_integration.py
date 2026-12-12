"""End-to-end integration test on synthetic, locally-owned footage.

This test exercises acquisition (local), vertical rendering, captions, title
overlays, music mixing, compilation, draft metadata, and a dry run. It is
skipped automatically when FFmpeg/FFprobe are not installed.
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from processing.config import Config
from processing.environment import detect_binaries
from processing.pipeline import Pipeline
from processing.utils import media_info, run

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


@unittest.skipUnless(FFMPEG and FFPROBE, "FFmpeg/FFprobe are required for the integration test")
class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.source = cls.root / "source.mp4"
        cls.music = cls.root / "bed.wav"
        run([
            FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=4",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=4",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k", "-shortest", str(cls.source),
        ], timeout=180)
        run([
            FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=3",
            "-c:a", "pcm_s16le", str(cls.music),
        ], timeout=60)

        cls.config = Config.from_defaults(cls.root, {
            "paths": {
                "downloads": str(cls.root / "downloads"),
                "work": str(cls.root / "work"),
                "output_shorts": str(cls.root / "output" / "shorts"),
                "output_compilations": str(cls.root / "output" / "compilations"),
                "output_metadata": str(cls.root / "output" / "metadata"),
                "logs": str(cls.root / "logs"),
            },
            "video": {"fps": 24, "crf": 30, "preset": "ultrafast"},
            "titles": {"enabled": True},
            "effects": {"zoom": 0.04, "fade_in": 0.2, "fade_out": 0.2},
            "subtitles": {"enabled": True, "highlight_words": True},
            "compilation": {"enabled": True, "filename": "TEST_COMPILATION.mp4"},
            "safety": {"min_free_gb": 0.05},
        })
        cls.clips = [
            {
                "name": "Integration clip one",
                "local_file": str(cls.source),
                "start": "00:00:00",
                "end": "00:00:01.5",
                "title": "INTEGRATION ONE",
                "category": "TEST",
                "rights": "owned",
                "synthetic": True,
                "attribution": "Synthetic test footage generated locally",
                "captions": [
                    {"start": "00:00:00.2", "end": "00:00:01.2", "text": "integration caption one"},
                ],
                "claims": [
                    {"text": "Synthetic pipeline test", "verified": True, "source": "local test harness"},
                ],
            },
            {
                "name": "Integration clip two",
                "local_file": str(cls.source),
                "start": "00:00:01.5",
                "end": "00:00:03.0",
                "title": "INTEGRATION TWO",
                "category": "TEST",
                "rights": "owned",
                "synthetic": True,
                "attribution": "Synthetic test footage generated locally",
                "music": str(cls.music),
                "captions": [
                    {"start": "00:00:00.2", "end": "00:00:01.2", "text": "integration caption two"},
                ],
            },
        ]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def make_pipeline(self) -> Pipeline:
        return Pipeline(
            self.config, self.root / "clips.yaml", force=False,
            dashboard=False, raw_clips=[dict(clip) for clip in self.clips],
        )

    def test_full_pipeline(self):
        pipeline = self.make_pipeline()
        with contextlib.redirect_stdout(io.StringIO()):
            dry_code = pipeline.dry_run("all", dashboard=False)
        self.assertEqual(dry_code, 0, f"dry run failed: {pipeline.failures}")

        pipeline = self.make_pipeline()
        with contextlib.redirect_stdout(io.StringIO()):
            code = pipeline.production("all")
        self.assertEqual(code, 0, f"pipeline failed: {pipeline.failures}")
        self.assertEqual(pipeline.failures, [])

        shorts_dir = self.config.path("paths.output_shorts")
        comp_dir = self.config.path("paths.output_compilations")
        meta_dir = self.config.path("paths.output_metadata")
        shorts = sorted(shorts_dir.glob("*.mp4"))
        self.assertEqual(len(shorts), 2, f"expected 2 shorts, found {[p.name for p in shorts]}")

        for short in shorts:
            info = media_info(FFPROBE, short)
            self.assertTrue(info["has_video"], short.name)
            self.assertTrue(info["has_audio"], short.name)
            self.assertEqual((info["width"], info["height"]), (1080, 1920))
            self.assertEqual(info["video_codec"], "h264")
            self.assertEqual(info["audio_codec"], "aac")
            self.assertAlmostEqual(info["duration"], 1.5, delta=0.3)
            self.assertAlmostEqual(info["fps"], 24.0, delta=0.1)

        compilation = comp_dir / "TEST_COMPILATION.mp4"
        self.assertTrue(compilation.is_file(), "compilation was not produced")
        comp_info = media_info(FFPROBE, compilation)
        self.assertEqual((comp_info["width"], comp_info["height"]), (1080, 1920))
        self.assertTrue(comp_info["has_audio"])
        self.assertAlmostEqual(comp_info["duration"], 3.0, delta=0.5)

        short_meta = meta_dir / f"{shorts[0].stem}.json"
        self.assertTrue(short_meta.is_file(), "short metadata was not written")
        payload = json.loads(short_meta.read_text(encoding="utf-8"))
        self.assertEqual(payload["publishing"]["status"], "draft")
        self.assertFalse(payload["publishing"]["auto_publish"])
        self.assertEqual(payload["source"]["rights_attestation"], "owned")
        self.assertTrue(payload["source"]["synthetic"])
        self.assertIn("Synthetic pipeline test", payload["description"])

        comp_meta = meta_dir / "TEST_COMPILATION.json"
        self.assertTrue(comp_meta.is_file(), "compilation metadata was not written")
        comp_payload = json.loads(comp_meta.read_text(encoding="utf-8"))
        self.assertEqual(comp_payload["publishing"]["status"], "draft")
        self.assertEqual(len(comp_payload["clips"]), 2)

        summaries = list(meta_dir.glob("run_*.json"))
        self.assertTrue(summaries, "run summary was not written")

    def test_compile_reuses_existing_shorts(self):
        pipeline = self.make_pipeline()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(pipeline.production("all"), 0)
        # Second pass with --compile semantics should find the shorts and not re-render.
        pipeline = self.make_pipeline()
        with contextlib.redirect_stdout(io.StringIO()):
            code = pipeline.production("compile")
        self.assertEqual(code, 0, f"compile failed: {pipeline.failures}")
        self.assertTrue((self.config.path("paths.output_compilations") / "TEST_COMPILATION.mp4").is_file())
        self.assertEqual(pipeline.state.processed_done, 2)

    def test_render_is_idempotent(self):
        pipeline = self.make_pipeline()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(pipeline.production("edit"), 0)
        first = sorted(self.config.path("paths.output_shorts").glob("*.mp4"))
        first_mtimes = {p.name: p.stat().st_mtime_ns for p in first}
        pipeline = self.make_pipeline()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(pipeline.production("edit"), 0)
        second = sorted(self.config.path("paths.output_shorts").glob("*.mp4"))
        self.assertEqual({p.name for p in first}, {p.name for p in second})
        for path in second:
            self.assertEqual(path.stat().st_mtime_ns, first_mtimes[path.name])
        self.assertTrue(all(result.reused for result in pipeline._load_existing_results(
            pipeline.validation.clips
        )[0]))


if __name__ == "__main__":
    unittest.main()
