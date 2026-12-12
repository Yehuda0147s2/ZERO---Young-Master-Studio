"""Subtitle parsing, caption splitting, and ASS/SRT output tests."""

from __future__ import annotations

import unittest

from processing.subtitles import (
    Caption,
    estimate_word_timings,
    hex_to_ass_color,
    parse_srt,
    split_caption,
    to_ass,
    to_srt,
)

SRT = """\
1
00:00:01,500 --> 00:00:04,000
First line
second line

2
00:00:05.250 --> 00:00:06.750
Second caption
"""


class SrtTests(unittest.TestCase):
    def test_parse_srt(self):
        captions = parse_srt(SRT)
        self.assertEqual(len(captions), 2)
        self.assertEqual(captions[0].start, 1.5)
        self.assertEqual(captions[0].end, 4.0)
        self.assertEqual(captions[0].text, "First line\nsecond line")
        self.assertAlmostEqual(captions[1].start, 5.25)
        self.assertAlmostEqual(captions[1].end, 6.75)

    def test_srt_roundtrip(self):
        text = to_srt(parse_srt(SRT))
        self.assertIn("00:00:01,500 --> 00:00:04,000", text)
        self.assertIn("00:00:05,250 --> 00:00:06,750", text)
        self.assertEqual(len(parse_srt(text)), 2)

    def test_invalid_blocks_are_ignored(self):
        self.assertEqual(parse_srt("no timings here"), [])
        self.assertEqual(parse_srt("1\n00:00:05,000 --> 00:00:01,000\ntext"), [])


class WordTimingTests(unittest.TestCase):
    def test_estimated_timings_cover_the_span(self):
        words = estimate_word_timings("one two three", 0.0, 3.0)
        self.assertEqual([w["text"] for w in words], ["one", "two", "three"])
        self.assertAlmostEqual(words[0]["start"], 0.0)
        self.assertAlmostEqual(words[-1]["end"], 3.0)
        for word in words:
            self.assertGreater(word["end"], word["start"])
        for previous, current in zip(words, words[1:]):
            self.assertGreaterEqual(current["start"], previous["start"])

    def test_empty_input(self):
        self.assertEqual(estimate_word_timings("", 0, 1), [])
        self.assertEqual(estimate_word_timings("same", 1, 1), [])


class AssTests(unittest.TestCase):
    def test_ass_header_and_karaoke(self):
        text = to_ass([Caption(0.0, 2.0, "Hello world")], highlight_words=True)
        self.assertIn("[Script Info]", text)
        self.assertIn("PlayResX: 1080", text)
        self.assertIn("PlayResY: 1920", text)
        self.assertIn("Dialogue:", text)
        self.assertIn("\\k", text)
        self.assertIn("Hello", text)

    def test_ass_plain_output(self):
        text = to_ass([Caption(0.0, 2.0, "Hello world")], highlight_words=False)
        self.assertNotIn("\\k", text)
        self.assertIn("Hello world", text)

    def test_ass_skips_empty_and_invalid(self):
        text = to_ass([Caption(0, 0, "x"), Caption(0, 1, "   ")], highlight_words=False)
        self.assertNotIn("Dialogue:", text)

    def test_color_conversion(self):
        self.assertEqual(hex_to_ass_color("#F5C518"), "&H0018C5F5")
        self.assertEqual(hex_to_ass_color("fff"), "&H00FFFFFF")
        self.assertEqual(hex_to_ass_color("nothex"), "&H00FFFFFF")


class SplitTests(unittest.TestCase):
    def test_long_caption_splits_and_preserves_span(self):
        caption = Caption(1.0, 5.0, "This is a long caption that should be split into several readable pieces")
        parts = split_caption(caption, max_chars=20)
        self.assertGreater(len(parts), 1)
        self.assertAlmostEqual(parts[0].start, 1.0)
        self.assertAlmostEqual(parts[-1].end, 5.0)
        for part in parts:
            self.assertLessEqual(len(part.text), 20)
        for previous, current in zip(parts, parts[1:]):
            self.assertAlmostEqual(previous.end, current.start)

    def test_short_caption_unchanged(self):
        caption = Caption(0.0, 1.0, "Short")
        self.assertEqual(split_caption(caption, max_chars=20), [caption])


if __name__ == "__main__":
    unittest.main()
