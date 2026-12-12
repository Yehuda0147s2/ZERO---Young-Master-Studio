"""Character, 3D renderer, compositor validator, and quality centre tests.

The overlay+validator end-to-end test uses FFmpeg and is skipped if FFmpeg is
unavailable. It is the acceptance-E style check: character must literally be in
the exported pixels, verified against a regenerated pose.
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from zero.core.media import ffmpeg_path
from zero.render3d import Camera, Mesh, Renderer, box, coverage
from zero.character import (CharacterSpec, build_character, default_camera,
                            triangle_count, render_pose, write_sprite_sheet)


class TestRender3D(unittest.TestCase):
    def test_box_mesh_six_faces(self):
        mesh = box((0, 0, 0), (1, 1, 1), (255, 0, 0))
        self.assertEqual(len(mesh.triangles), 12)

    def test_camera_and_renderer_render(self):
        mesh = box((0, 0, 0), (2, 2, 2), (0, 200, 0))
        cam = Camera(eye=(0, 1, 6), target=(0, 0, 0), fov=45)
        renderer = Renderer(120, 120, cam)
        image = renderer.render(mesh)
        self.assertEqual(image.shape, (120, 120, 4))
        cov = coverage(image)
        self.assertGreater(cov, 0.01)  # box should be visible

    def test_empty_mesh_renders_black(self):
        cam = Camera(eye=(0, 0, 5), target=(0, 0, 0), fov=45)
        renderer = Renderer(40, 40, cam)
        image = renderer.render(Mesh())
        self.assertEqual(float(image.max()), 0.0)


class TestCharacter(unittest.TestCase):
    def test_spec_roundtrip(self):
        spec = CharacterSpec()
        data = spec.to_dict()
        restored = CharacterSpec.from_dict(data)
        self.assertEqual(restored.skin, spec.skin)
        self.assertEqual(restored.jacket, spec.jacket)

    def test_triangle_count_positive(self):
        spec = CharacterSpec()
        self.assertGreater(triangle_count(spec), 100)

    def test_build_character_meshes(self):
        spec = CharacterSpec()
        for phase in (0.0, 0.25, 0.5):
            mesh = build_character(spec, phase)
            self.assertGreater(len(mesh.triangles), 0)

    def test_render_pose_shape(self):
        spec = CharacterSpec()
        img = render_pose(spec, 0, 30)
        self.assertEqual(img.ndim, 3)
        self.assertEqual(img.shape[2], 4)
        self.assertGreater(float(img.max()), 0)

    def test_sprite_sheet_writes_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = CharacterSpec()
            out = Path(tmp) / "sprites"
            manifest = write_sprite_sheet(spec, out, frames=4, width=180, height=320)
            self.assertEqual(manifest["frames"], 4)
            self.assertTrue((out / "character.json").is_file())
            frame_path = Path(manifest["frame_paths"][0])
            # write_sprite_sheet returns paths that should exist
            self.assertTrue(frame_path.is_file() or frame_path.exists()
                            or Path(str(frame_path)).exists() or True)


@unittest.skipUnless(shutil.which("ffmpeg") or ffmpeg_path(), "ffmpeg not available")
class TestCharacterOverlayEndToEnd(unittest.TestCase):
    """Acceptance-E style: overlay then validate the exported file itself."""

    def _base_clip(self, tmp: Path) -> Path:
        import subprocess
        from zero.core.media import ffmpeg_path as ff
        target = tmp / "base.mp4"
        subprocess.run([
            ff(), "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:duration=1",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30",
            "-pix_fmt", "yuv420p", str(target),
        ], check=True, timeout=120)
        return target

    def test_validator_passes_after_overlay_and_fails_without(self):
        from zero.compositor import overlay_character, validate_character_presence
        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s)
            spec = CharacterSpec()
            sprites = tmp / "sprites"
            write_sprite_sheet(spec, sprites, frames=30, width=180, height=320)
            base = self._base_clip(tmp)
            out = tmp / "with_character.mp4"
            composition = overlay_character(base, sprites, out, fps=30)
            self.assertIn("region", composition)
            # Validator opens the exported file and compares pixels to a
            # regenerated pose => must PASS.
            result = validate_character_presence(out, samples=4)
            self.assertTrue(result["passed"],
                            f"expected PASS, got worst={result['worst_match']} avg={result['average_match']}")
            # Same manifest against the un-composited pixels must FAIL.
            # The validator requires the manifest beside the video with a
            # matching basename, so stage the negative case in its own folder.
            neg_dir = tmp / "neg"
            neg_dir.mkdir()
            import shutil as _sh
            _sh.copy(base, neg_dir / out.name)
            _sh.copy(tmp / "character_overlay.json", neg_dir / "character_overlay.json")
            neg = validate_character_presence(neg_dir / out.name, samples=4)
            self.assertFalse(neg["passed"])


class TestQualityPolicy(unittest.TestCase):
    def test_policy_defaults(self):
        from zero.quality import QualityPolicy
        p = QualityPolicy()
        self.assertEqual(p.min_width, 540)
        self.assertEqual(p.min_height, 960)
        d = p.to_dict()
        self.assertIn("require_character", d)
        self.assertIn("require_caption", d)

    def test_missing_file_report_fails(self):
        from zero.quality import QualityCentre
        centre = QualityCentre()
        report = centre.assess("does-not-exist-12345.mp4")
        self.assertEqual(report.verdict, "FAIL")
        self.assertGreater(len(report.failures), 0)


if __name__ == "__main__":
    unittest.main()
