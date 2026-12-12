"""Crop math and framing position tests."""

from __future__ import annotations

import unittest

from processing.cropper import compute_crop, resolve_position
from processing.utils import ZeroError


class CropMathTests(unittest.TestCase):
    def test_exact_ratio_only_scales(self):
        plan = compute_crop(1080, 1920)
        self.assertEqual(plan.mode, "exact")
        self.assertEqual(plan.filters[0], "scale=1080:1920:flags=lanczos")
        self.assertEqual(plan.offset, (0, 0))

    def test_landscape_is_cropped_horizontally(self):
        plan = compute_crop(1920, 1080, 1080, 1920, 0.5)
        self.assertEqual(plan.mode, "horizontal")
        self.assertEqual(plan.scaled, (3412, 1920))
        self.assertEqual(plan.offset, (1166, 0))
        self.assertIn("crop=1080:1920:1166:0", plan.filters)
        self.assertIn("setsar=1", plan.filters)

    def test_landscape_positions_clamp(self):
        left = compute_crop(1920, 1080, 1080, 1920, 0.0)
        right = compute_crop(1920, 1080, 1080, 1920, 1.0)
        self.assertEqual(left.offset, (0, 0))
        self.assertEqual(right.offset, (2332, 0))

    def test_narrow_source_is_cropped_vertically(self):
        plan = compute_crop(600, 1200, 1080, 1920, 0.5)
        self.assertEqual(plan.mode, "vertical")
        self.assertEqual(plan.scaled, (1080, 2160))
        self.assertEqual(plan.offset, (0, 120))
        self.assertIn("crop=1080:1920:0:120", plan.filters)

    def test_invalid_dimensions(self):
        with self.assertRaises(ZeroError):
            compute_crop(0, 100)
        with self.assertRaises(ZeroError):
            compute_crop(100, 100, 1081, 1920)

    def test_position_is_clamped(self):
        plan = compute_crop(1920, 1080, 1080, 1920, 5.0)
        self.assertEqual(plan.position, 1.0)


class PositionTests(unittest.TestCase):
    def test_named_positions(self):
        self.assertEqual(resolve_position("left")[0], 0.12)
        self.assertEqual(resolve_position("center")[0], 0.5)
        self.assertEqual(resolve_position("right")[0], 0.88)

    def test_configured_position_clamped(self):
        self.assertEqual(resolve_position("position", -1)[0], 0.0)
        self.assertEqual(resolve_position("position", 9)[0], 1.0)

    def test_subject_without_analyzer_falls_back(self):
        position, detail = resolve_position("subject")
        self.assertEqual(position, 0.5)
        self.assertIn("fallback", detail)

    def test_subject_uses_analyzer(self):
        position, detail = resolve_position("subject", analyzer=lambda: (0.73, "motion found"))
        self.assertAlmostEqual(position, 0.73)
        self.assertEqual(detail, "motion found")

    def test_subject_analyzer_failure_falls_back(self):
        def boom():
            raise RuntimeError("open failed")

        position, detail = resolve_position("subject", analyzer=boom)
        self.assertEqual(position, 0.5)
        self.assertIn("centered fallback", detail)

    def test_unknown_mode_raises(self):
        with self.assertRaises(ZeroError):
            resolve_position("magic")


if __name__ == "__main__":
    unittest.main()
