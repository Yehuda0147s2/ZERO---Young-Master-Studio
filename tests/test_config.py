"""Config loading and clip validation tests, including rights/claims guard rails."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from processing.config import Config, load_clips, load_config, validate_clip, validate_clips

BASE = {
    "name": "Test clip",
    "url": "https://www.youtube.com/watch?v=abc123",
    "start": "00:00:01",
    "end": "00:00:05",
    "rights": "permission",
}


class ConfigLoadingTests(unittest.TestCase):
    def test_defaults_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text("project:\n  name: Demo\nvideo:\n  width: 720\n", encoding="utf-8")
            config = load_config(path)
            self.assertEqual(config.get("project.name"), "Demo")
            self.assertEqual(config.get("video.width"), 720)
            self.assertEqual(config.get("video.height"), 1920)
            self.assertEqual(config.width, 720)
            self.assertEqual(config.root, Path(tmp).resolve())

    def test_missing_config_raises(self):
        from processing.utils import ZeroError

        with self.assertRaises(ZeroError):
            load_config(Path(tempfile.gettempdir()) / "nope-zero-config.yaml")

    def test_load_clips(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clips.yaml"
            path.write_text("clips:\n  - name: A\n    url: https://x.test/v\n", encoding="utf-8")
            self.assertEqual(load_clips(path)[0]["name"], "A")
            path.write_text("clips: []\n", encoding="utf-8")
            from processing.utils import ZeroError

            with self.assertRaises(ZeroError):
                load_clips(path)
            with self.assertRaises(ZeroError):
                load_clips(Path(tmp) / "missing.yaml")


class ClipValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = Config.from_defaults(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def validate(self, raw, **kwargs):
        return validate_clip(raw, 1, self.config, **kwargs)

    def test_valid_url_clip(self):
        clip, errors, warnings = self.validate(BASE)
        self.assertEqual(errors, [])
        self.assertIsNotNone(clip)
        self.assertEqual(clip.duration, 4.0)
        self.assertEqual(clip.rights, "permission")
        self.assertTrue(clip.output_name.endswith(".mp4"))
        self.assertIn("01_test-clip_1s-5s_", clip.output_name)

    def test_missing_fields(self):
        _, errors, _ = self.validate({})
        joined = " ".join(errors)
        self.assertIn("missing required field: name", joined)
        self.assertIn("missing required field: start", joined)
        self.assertIn("missing required field: end", joined)
        self.assertIn("one of 'url' or 'local_file'", joined)
        self.assertIn("missing 'rights'", joined)

    def test_placeholder_and_invalid_urls(self):
        for url in (
            "AUTHORIZED_VIDEO_URL",
            "not-a-url",
            "https://example.com/watch",
            "https://example.org/x",
            "ftp://media.test/video.mp4",
            "https://site.test/<video>",
        ):
            with self.subTest(url=url):
                clip, errors, _ = self.validate({**BASE, "url": url})
                self.assertIsNone(clip)
                self.assertTrue(any("URL" in e or "placeholder" in e for e in errors))

    def test_cannot_use_url_and_local_file(self):
        local = self.root / "clip.mp4"
        local.write_bytes(b"x")
        _, errors, _ = self.validate({**BASE, "local_file": str(local)})
        self.assertIn("use either 'url' or 'local_file', not both", errors)

    def test_missing_local_file(self):
        _, errors, _ = self.validate(
            {**BASE, "url": "", "local_file": str(self.root / "missing.mp4")}
        )
        self.assertTrue(any("does not exist" in e for e in errors))

    def test_local_file_allowed_when_not_checking_files(self):
        clip, errors, _ = self.validate(
            {**BASE, "url": "", "local_file": "missing.mp4"}, check_files=False
        )
        self.assertEqual(errors, [])
        self.assertIsNotNone(clip)
        # clip.local_file comes from Config.resolve(), which expands
        # Windows 8.3 short names (e.g. RUNNER~1 -> runneradmin) that
        # TemporaryDirectory paths may contain on CI runners.
        self.assertEqual(clip.local_file, (self.root / "missing.mp4").resolve())

    def test_bad_time_ranges(self):
        _, errors, _ = self.validate({**BASE, "start": "00:00:05", "end": "00:00:05"})
        self.assertTrue(any("must be greater" in e for e in errors))
        _, errors, _ = self.validate({**BASE, "start": "00:00:00", "end": "00:00:00.5"})
        self.assertTrue(any("minimum is 1s" in e for e in errors))
        _, _, warnings = self.validate({**BASE, "start": 0, "end": 200})
        self.assertTrue(any("longer than" in w for w in warnings))

    def test_rights_must_be_known_value(self):
        _, errors, _ = self.validate({**BASE, "rights": "stolen"})
        self.assertTrue(any("invalid rights value" in e for e in errors))

    def test_verified_claims_need_source(self):
        _, errors, _ = self.validate(
            {**BASE, "claims": [{"text": "Has heists", "verified": True}]}
        )
        self.assertTrue(any("verified claim needs a 'source'" in e for e in errors))
        clip, errors, _ = self.validate({
            **BASE,
            "claims": [
                {"text": "Has heists", "verified": True, "source": "official trailer"},
                {"text": "Cheat code X", "verified": False},
            ],
        })
        self.assertEqual(errors, [])
        self.assertEqual(len(clip.verified_claims), 1)
        self.assertEqual(len(clip.unverified_claims), 1)
        self.assertEqual(clip.verified_claims[0]["source"], "official trailer")

    def test_captions_parsed(self):
        clip, errors, _ = self.validate({
            **BASE,
            "captions": [{"start": "00:00:01.5", "end": "00:00:03", "text": "Hello"}],
        })
        self.assertEqual(errors, [])
        self.assertEqual(clip.captions[0]["start"], 1.5)
        self.assertEqual(clip.captions[0]["end"], 3.0)

    def test_bad_caption_rejected(self):
        _, errors, _ = self.validate({
            **BASE,
            "captions": [{"start": "00:00:03", "end": "00:00:01", "text": "Backwards"}],
        })
        self.assertTrue(any("ends before it starts" in e for e in errors))

    def test_local_attribution_warning(self):
        local = self.root / "clip.mp4"
        local.write_bytes(b"x")
        clip, errors, warnings = self.validate(
            {**BASE, "url": "", "local_file": str(local), "rights": "owned"}
        )
        self.assertEqual(errors, [])
        self.assertTrue(any("attribution" in w for w in warnings))

    def test_duplicate_names(self):
        raw = [BASE, {**BASE, "url": "https://www.youtube.com/watch?v=other"}]
        result = validate_clips(raw, self.config, check_files=False)
        self.assertEqual(len(result.clips), 1)
        self.assertFalse(result.valid)
        self.assertTrue(any("duplicate clip name" in e for e in result.issues[1]["errors"]))


if __name__ == "__main__":
    unittest.main()
