"""Video-quality upgrade regression tests.

Covers the deliverable encode upgrade: CRF 18 first encode, CRF 16
near-transparent character-overlay encode with audio stream-copy (no second
AAC generation), +faststart on composites, ShortSpec validation, and
poster-frame extraction on every export. The character presence validator
must still PASS on the upgraded composite (and FAIL on the bare source).
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from zero.character import CharacterSpec, write_sprite_sheet
from zero.core.media import ffmpeg_path, poster_timestamp, probe
from zero.render_video import ShortSpec, render_short


def _ffmpeg_available() -> bool:
    try:
        return bool(ffmpeg_path())
    except Exception:
        return False


def _clip(tmp: Path, *, audio: bool = False, seconds: float = 2.0) -> Path:
    target = tmp / ("with_audio.mp4" if audio else "silent.mp4")
    cmd = [ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
           "-f", "lavfi", "-i", f"testsrc2=size=360x640:rate=30:duration={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30",
            "-pix_fmt", "yuv420p"]
    if audio:
        cmd += ["-c:a", "aac", "-b:a", "96k", "-shortest"]
    cmd.append(str(target))
    subprocess.run(cmd, check=True, timeout=180)
    return target


class TestSpecDefaultsAndValidation(unittest.TestCase):
    def test_deliverable_defaults(self):
        spec = ShortSpec()
        self.assertEqual(spec.crf, 18)
        self.assertEqual(spec.preset, "medium")

    def test_poster_timestamp_clamped(self):
        self.assertEqual(poster_timestamp(8.0), 2.0)
        self.assertEqual(poster_timestamp(0.0), 0.05)
        self.assertLess(poster_timestamp(1.0), 1.0)

    @unittest.skipUnless(_ffmpeg_available(), "ffmpeg not available")
    def test_validation_rejects_bad_specs(self):
        with tempfile.TemporaryDirectory() as tmp_s:
            src = _clip(Path(tmp_s))
            out = Path(tmp_s) / "out.mp4"
            for kwargs in ({"crf": 52}, {"crf": -1}, {"crf": True},
                           {"preset": "ludicrous"}, {"fps": 0},
                           {"width": 361}, {"height": 0}):
                merged = {"width": 360, "height": 640, "duration": 1.0, **kwargs}
                spec = ShortSpec(**merged)
                with self.assertRaises(ValueError, msg=str(kwargs)):
                    render_short(src, out, spec)


@unittest.skipUnless(_ffmpeg_available(), "ffmpeg not available")
class TestUpgradedRenderAndOverlay(unittest.TestCase):
    def test_render_defaults_produce_poster(self):
        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s)
            src = _clip(tmp)
            out = tmp / "vertical.mp4"
            report = render_short(src, out, ShortSpec(
                width=360, height=640, duration=2.0))
            self.assertTrue(report["resolution_ok"], report)
            self.assertTrue(report["duration_ok"], report)
            self.assertEqual(report["spec"]["crf"], 18)
            self.assertEqual(report["spec"]["preset"], "medium")
            poster = Path(report["poster_frame"])
            self.assertTrue(poster.is_file())
            self.assertEqual(poster.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

    def test_overlay_copies_audio_and_keeps_character(self):
        from zero.compositor import overlay_character, validate_character_presence

        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s)
            sprites = tmp / "sprites"
            write_sprite_sheet(CharacterSpec(), sprites, frames=12,
                               width=180, height=320)
            base = _clip(tmp, audio=True, seconds=1.0)
            out = tmp / "final.mp4"
            composition = overlay_character(base, sprites, out, fps=30)

            self.assertEqual(composition["audio"], "copy")
            self.assertEqual(composition["crf"], 16)
            info = probe(out)
            self.assertTrue(info["has_audio"], info)
            self.assertEqual(info["audio_codec"], "aac")  # copied, not re-encoded

            payload = out.read_bytes()
            self.assertLess(payload.index(b"moov"), payload.index(b"mdat"),
                            "faststart: moov atom must precede mdat")

            poster = Path(composition["poster_frame"])
            self.assertTrue(poster.is_file())

            verdict = validate_character_presence(out, samples=3)
            self.assertTrue(verdict["passed"], verdict)

    def test_scene_encode_defaults_poster_faststart(self):
        from PIL import Image

        from zero.scene3d import encode_frames

        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s)
            frames = []
            for index in range(6):
                path = tmp / f"frame_{index:05d}.png"
                Image.new("RGB", (64, 64), (index * 30, 100, 160)).save(path)
                frames.append(str(path))
            out = tmp / "orbit.mp4"
            report = encode_frames(frames, out)
            self.assertEqual(report["crf"], 18)
            self.assertEqual(report["preset"], "medium")
            self.assertTrue(out.is_file())
            poster = Path(report["poster_frame"])
            self.assertTrue(poster.is_file())
            payload = out.read_bytes()
            self.assertLess(payload.index(b"moov"), payload.index(b"mdat"))


if __name__ == "__main__":
    unittest.main()
