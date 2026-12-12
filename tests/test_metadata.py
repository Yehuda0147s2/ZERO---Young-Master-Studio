"""Draft metadata tests: draft-only status, attribution, and claim handling."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from processing.config import Clip, Config
from processing.cropper import CropPlan
from processing.editor import EditedResult
from processing.metadata import build_compilation_metadata, build_short_metadata


def make_clip(**kwargs):
    data = {
        "index": 1,
        "name": "Test clip",
        "title": "Test title",
        "category": "GAMING",
        "start": 0.0,
        "end": 3.0,
        "rights": "owned",
        "attribution": "Gameplay capture by Operator",
        "creator": "Operator",
        "source_title": "Operator source",
        "description": "A short edit.",
        "hashtags": ["GamingShorts", "Vertical", "gaming"],
        "claims": [
            {"text": "Feature exists", "verified": True, "source": "official trailer"},
            {"text": "Cheat code X", "verified": False, "source": ""},
        ],
        "synthetic": False,
    }
    data.update(kwargs)
    return Clip(**data)


def make_result(clip, path: Path) -> EditedResult:
    crop = CropPlan(
        filters=[], source=(1920, 1080), target=(1080, 1920), scaled=(3412, 1920),
        offset=(1166, 0), position=0.5, mode="horizontal", detail="horizontal crop",
    )
    media = {
        "duration": 3.0, "width": 1080, "height": 1920, "fps": 30.0,
        "video_codec": "h264", "audio_codec": "aac", "size_bytes": 1234,
    }
    return EditedResult(
        clip=clip, path=path, media=media, crop=crop,
        captions_source="manual+estimated-karaoke", duration=3.0,
        warnings=["content-aware crop is a motion-centroid heuristic"],
    )


class ShortMetadataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = Config.from_defaults(self.root)
        self.result = make_result(make_clip(), self.root / "01_test.mp4")

    def tearDown(self):
        self.tmp.cleanup()

    def test_draft_only(self):
        meta = build_short_metadata(self.result, self.config)
        self.assertEqual(meta["publishing"]["status"], "draft")
        self.assertFalse(meta["publishing"]["auto_publish"])
        self.assertEqual(meta["video"]["width"], 1080)
        self.assertEqual(meta["video"]["height"], 1920)
        self.assertEqual(meta["source"]["rights_attestation"], "owned")
        self.assertFalse(meta["source"]["synthetic"])

    def test_verified_claims_are_attributed(self):
        meta = build_short_metadata(self.result, self.config)
        description = meta["description"]
        self.assertIn("Verified notes:", description)
        self.assertIn("Feature exists", description)
        self.assertIn("official trailer", description)
        self.assertNotIn("Cheat code X", description)
        self.assertEqual(len(meta["claims"]["verified"]), 1)
        self.assertEqual(len(meta["claims"]["unverified"]), 1)
        self.assertEqual(meta["claims"]["unverified"][0]["status"], "unverified")

    def test_hashtags_are_clean_and_deduped(self):
        meta = build_short_metadata(self.result, self.config)
        self.assertEqual(meta["hashtags"], ["GamingShorts", "Vertical", "gaming", "Shorts"])
        self.assertTrue(all(not tag.startswith("#") for tag in meta["hashtags"]))
        self.assertIn("#GamingShorts", meta["hashtags_text"])

    def test_synthetic_disclosure(self):
        result = make_result(
            make_clip(synthetic=True, attribution="", source_title="Synthetic test footage"),
            self.root / "02_test.mp4",
        )
        meta = build_short_metadata(result, self.config)
        self.assertTrue(meta["source"]["synthetic"])
        self.assertIn("Synthetic test footage", meta["description"])
        self.assertIn("does not depict GTA 6", meta["description"])

    def test_compilation_metadata(self):
        meta = build_compilation_metadata(
            self.root / "COMP.mp4",
            {"duration": 3.0, "width": 1080, "height": 1920, "fps": 30,
             "video_codec": "h264", "audio_codec": "aac", "size_bytes": 999},
            [self.result],
            self.config,
            warnings=["test warning"],
        )
        self.assertEqual(meta["publishing"]["status"], "draft")
        self.assertEqual(len(meta["clips"]), 1)
        self.assertEqual(meta["clips"][0]["title"], "Test title")
        self.assertEqual(meta["clips"][0]["rights_attestation"], "owned")
        self.assertIn("Gameplay capture by Operator", meta["description"])
        self.assertEqual(meta["warnings"], ["test warning"])


if __name__ == "__main__":
    unittest.main()
