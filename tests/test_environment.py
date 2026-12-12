"""Environment detection tests, including missing-dependency behaviour."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from processing.config import Config
from processing.environment import (
    Binaries,
    Check,
    EnvironmentReport,
    detect_binaries,
    format_report,
    inspect_environment,
)
from processing.fonts import FontChoice


class ReportTests(unittest.TestCase):
    def blocked_report(self) -> EnvironmentReport:
        return EnvironmentReport(
            checks=[
                Check("ffmpeg", "FFmpeg", False, True, "not found on PATH", "Install FFmpeg."),
                Check("font", "Title font", False, False, "no font", "Add a font."),
            ],
            binaries=Binaries(),
            font=FontChoice(None, "no font"),
            free_gb=10.0,
            platform_text="test host",
            project="ZERO",
        )

    def test_blocked_report_is_not_ready(self):
        report = self.blocked_report()
        self.assertFalse(report.ready)
        self.assertEqual(len(report.missing_required), 1)
        self.assertEqual(report.environment_status, "BLOCKED")
        text = format_report(report)
        self.assertIn("Verdict: BLOCKED", text)
        self.assertIn("[FAIL] FFmpeg", text)
        self.assertIn("[WARN] Title font", text)
        self.assertIn("Install FFmpeg.", text)

    def test_ready_requires_only_required_checks(self):
        report = EnvironmentReport(
            checks=[
                Check("ffmpeg", "FFmpeg", True, True, "ok"),
                Check("font", "Title font", False, False, "optional"),
            ],
            binaries=Binaries(ffmpeg="ffmpeg", ffprobe="ffprobe"),
            font=FontChoice(None, "no font"),
            free_gb=10.0,
            platform_text="test host",
            project="ZERO",
        )
        self.assertTrue(report.ready)
        self.assertIn("Verdict: READY", format_report(report))

    def test_as_dict_is_serialisable(self):
        payload = self.blocked_report().as_dict()
        self.assertFalse(payload["ready"])
        self.assertEqual(payload["checks"][0]["key"], "ffmpeg")
        self.assertIsNone(payload["binaries"]["ffmpeg"])


class DetectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = Config.from_defaults(
            self.tmp.name, {"safety": {"min_free_gb": 0.01}}
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_binaries_are_reported(self):
        with mock.patch("processing.environment.shutil.which", return_value=None), \
             mock.patch.dict(os.environ, {"ZERO_FFMPEG": "", "ZERO_FFPROBE": ""}):
            binaries = detect_binaries(self.config)
            self.assertIsNone(binaries.ffmpeg)
            self.assertIsNone(binaries.ffprobe)
            report = inspect_environment(self.config, check_writable=False)
            self.assertFalse(report.ready)
            ffmpeg_check = report.check("ffmpeg")
            self.assertIsNotNone(ffmpeg_check)
            self.assertFalse(ffmpeg_check.ok)
            self.assertFalse(report.check("ffprobe").ok)
            self.assertIn("BLOCKED", format_report(report))

    @unittest.skipUnless(os.name == "nt" or os.path.exists("/usr/bin"), "requires ffmpeg on PATH")
    def test_finds_real_media_binaries(self):
        binaries = detect_binaries(self.config)
        if not binaries.media_ready:
            self.skipTest("FFmpeg/FFprobe are not installed on this machine")
        report = inspect_environment(self.config, check_writable=False)
        self.assertTrue(report.check("ffmpeg").ok)
        self.assertTrue(report.check("ffprobe").ok)
        self.assertIn("ffmpeg", report.binaries.ffmpeg.lower())


if __name__ == "__main__":
    unittest.main()
