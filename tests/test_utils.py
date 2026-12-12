"""Unit tests for shared helpers: timecodes, naming, filesystem JSON."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from processing.utils import (
    clamp,
    clip_filename,
    clock,
    compact_time,
    even,
    ffmpeg_timestamp,
    human_bytes,
    iso_now,
    parse_timestamp,
    read_json,
    slugify,
    write_json,
)


class TimestampTests(unittest.TestCase):
    def test_accepts_seconds(self):
        self.assertEqual(parse_timestamp("75"), 75.0)
        self.assertEqual(parse_timestamp(42), 42.0)
        self.assertEqual(parse_timestamp(12.5), 12.5)

    def test_accepts_mm_ss(self):
        self.assertEqual(parse_timestamp("01:15"), 75.0)
        self.assertEqual(parse_timestamp("00:00:03.250"), 3.25)

    def test_accepts_hh_mm_ss(self):
        self.assertEqual(parse_timestamp("00:01:15.5"), 75.5)
        self.assertEqual(parse_timestamp("1:02:03"), 3723.0)

    def test_rejects_bad_values(self):
        for bad in ("", "abc", "1:75", "00:00:60", "-5", "1:2:3:4", None, True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_timestamp(bad)

    def test_ffmpeg_timestamp(self):
        self.assertEqual(ffmpeg_timestamp(75.5), "00:01:15.500")
        self.assertEqual(ffmpeg_timestamp(0), "00:00:00.000")
        self.assertEqual(ffmpeg_timestamp(3661.25), "01:01:01.250")

    def test_display_helpers(self):
        self.assertEqual(clock(75), "01:15")
        self.assertEqual(compact_time(75), "1m15s")
        self.assertEqual(compact_time(3725), "1h2m5s")
        self.assertEqual(compact_time(9), "9s")


class NamingTests(unittest.TestCase):
    def test_slugify(self):
        self.assertEqual(slugify("Gameplay Highlight - Day 01!"), "gameplay-highlight-day-01")
        self.assertEqual(slugify("   "), "clip")

    def test_clip_filename_is_deterministic_and_unique(self):
        first = clip_filename(1, "Chase", 75, 105, "https://a.example")
        second = clip_filename(1, "Chase", 75, 105, "https://a.example")
        other = clip_filename(1, "Chase", 75, 105, "https://b.example")
        self.assertEqual(first, second)
        self.assertNotEqual(first, other)
        self.assertTrue(first.startswith("01_chase_1m15s-1m45s_"))
        self.assertTrue(first.endswith(".mp4"))

    def test_numeric_helpers(self):
        self.assertEqual(even(3413), 3412)
        self.assertEqual(even(3412), 3412)
        self.assertEqual(clamp(5, 0, 1), 1)
        self.assertEqual(clamp(-5, 0, 1), 0)
        self.assertEqual(human_bytes(1024), "1.0 KB")


class JsonTests(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "data.json"
            write_json(path, {"a": 1, "unicode": "héllo"})
            self.assertEqual(read_json(path), {"a": 1, "unicode": "héllo"})
            self.assertIsNone(read_json(Path(tmp) / "missing.json"))
            self.assertEqual(read_json(Path(tmp) / "missing.json", {}), {})

    def test_iso_now_is_iso(self):
        value = iso_now()
        self.assertIn("T", value)


if __name__ == "__main__":
    unittest.main()
