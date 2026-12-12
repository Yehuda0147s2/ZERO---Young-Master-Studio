"""Title-card rendering tests (Pillow overlay pipeline)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from processing.config import Config
from processing.editor import render_title_png


class TitleCardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = Config.from_defaults(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_renders_rgba_png(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        path = render_title_png(
            "A very long gameplay title that should wrap across lines cleanly",
            "gaming",
            width=1080,
            height=1920,
            config=self.config,
            font_path=None,
            cache_dir=self.root / "cache",
        )
        self.assertIsNotNone(path)
        self.assertTrue(path.is_file())
        with Image.open(path) as image:
            self.assertEqual(image.size, (1080, 1920))
            self.assertEqual(image.mode, "RGBA")

    def test_disabled_returns_none(self):
        self.config.set("titles.enabled", False)
        self.assertIsNone(render_title_png(
            "Title", "gaming", width=1080, height=1920,
            config=self.config, font_path=None, cache_dir=self.root / "cache",
        ))

    def test_empty_title_returns_none(self):
        self.assertIsNone(render_title_png(
            "   ", "gaming", width=1080, height=1920,
            config=self.config, font_path=None, cache_dir=self.root / "cache",
        ))

    def test_cache_reuses_file(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow is not installed")
        kwargs = dict(
            width=1080, height=1920, config=self.config,
            font_path=None, cache_dir=self.root / "cache",
        )
        first = render_title_png("Cached title", "gaming", **kwargs)
        second = render_title_png("Cached title", "gaming", **kwargs)
        self.assertEqual(first, second)
        self.assertTrue(first.is_file())


if __name__ == "__main__":
    unittest.main()
