"""Scripted-video tests: structure, templates, backgrounds, voice direction.

Deterministic unit tests use fake providers and tiny renders; the real
SAPI/faster-whisper path is exercised only in the skip-aware E2E test.
"""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from zero.app import ZeroStudio
from zero.backgrounds import animate_background, generate_background
from zero.character import CharacterSpec, quality_spec, write_sprite_sheet
from zero.core.media import ffmpeg_path, probe
from zero.errors import ValidationError
from zero.framecheck import bars, sample_frames
from zero.orchestrator import ZeroOrchestrator
from zero.providers.base import FasterWhisperProvider, WindowsSapiProvider
from zero.render3d import Renderer, box
from zero.render_video import ShortSpec, build_filters, render_short
from zero.scripting import assemble, estimate_duration, normalize_script
from zero.templates import make_cards, render_card
from zero.theming import get_palette

SCRIPT = {
    "sections": [
        {"role": "hook", "narration": "Stop scrolling. This saves your weekends.",
         "onscreen": "Stop scrolling!"},
        {"role": "lockin", "narration": "In thirty seconds: plan, film, publish."},
        {"role": "body", "narration": "First, plan the whole video on paper today."},
        {"role": "rehook", "narration": "But step two is where money is saved."},
        {"role": "body", "narration": "Second, film with what you already own."},
        {"role": "closing", "narration": "That is the whole simple system."},
        {"role": "cta", "narration": "Grab the free weekend checklist tonight.",
         "lead_magnet": {"offer": "Free weekend planning checklist", "keyword": "PLAN"}},
    ]
}


def _tts_available() -> bool:
    return WindowsSapiProvider().status().available


def _stt_available() -> bool:
    return FasterWhisperProvider().status().available


def _make_clip(path: Path, seconds: int = 4) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc2=size=720x1280:rate=30:duration={seconds}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
        "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", str(path),
    ], check=True, timeout=180)
    return path


class _FakeProviders:
    """Deterministic TTS/STT stand-ins producing real 1-second WAVs."""

    def select(self, capability):
        class _Provider:
            id = "fake-tts"
            last_voice = "Fake Voice"
            voice = ""
        return _Provider()

    def synthesize(self, text, out_path, *, voice="", rate=None):
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([
            ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"sine=frequency=523:duration=1",
            "-c:a", "pcm_s16le", str(out_path),
        ], check=True, timeout=60)
        return out_path

    def transcribe(self, audio_path):
        return {"text": "heard words here", "captions": [[0.05, 0.9, "heard words"]],
                "segments": [], "provider": "fake-stt", "model": "fake",
                "language": "en"}


class TestScriptNormalize(unittest.TestCase):
    def test_valid_script_normalizes_with_blocks_and_warnings(self):
        script = normalize_script(SCRIPT)
        roles = [s["role"] for s in script["sections"]]
        self.assertEqual(roles[0], "hook")
        self.assertEqual(roles[1], "lockin")
        self.assertEqual([s["block"] for s in script["sections"] if s["role"] == "body"],
                         [1, 2])
        cta = script["sections"][-1]
        self.assertEqual(cta["lead_magnet"]["url"], "[add your link]")
        self.assertTrue(any("lead_magnet" in w for w in script["warnings"]))
        # One-second-per-word-ish estimates are positive and ordered.
        self.assertGreater(estimate_duration("one two three four"), 1.0)

    def test_placeholder_narration_rejected(self):
        bad = {"sections": [
            {"role": "hook", "narration": "[add narration]"},
            {"role": "body", "narration": "Real words here."},
        ]}
        with self.assertRaises(ValidationError):
            normalize_script(bad)

    def test_hook_must_be_first_and_cta_last(self):
        with self.assertRaises(ValidationError):
            normalize_script({"sections": [
                {"role": "body", "narration": "Body text here."},
                {"role": "hook", "narration": "Hook text here."},
            ]})
        with self.assertRaises(ValidationError):
            normalize_script({"sections": [
                {"role": "hook", "narration": "Hook text here."},
                {"role": "cta", "narration": "CTA text here."},
                {"role": "body", "narration": "Body text here."},
            ]})

    def test_two_rehooks_allowed_per_canonical_template(self):
        # Canonical order: hook → lockin → body → rehook → body →
        # rehook → [body] → closing → cta. Regression: the validator
        # used to reject the second rehook despite allowing repeats.
        script = normalize_script({"sections": [
            {"role": "hook", "narration": "Hook text here."},
            {"role": "lockin", "narration": "Lock-in text here."},
            {"role": "body", "narration": "Body one text."},
            {"role": "rehook", "narration": "Rehook one text."},
            {"role": "body", "narration": "Body two text."},
            {"role": "rehook", "narration": "Rehook two text."},
            {"role": "closing", "narration": "Closing text here."},
            {"role": "cta", "narration": "CTA text here.",
             "lead_magnet": {"offer": "Free thing", "keyword": "GO"}},
        ]})
        roles = [s["role"] for s in script["sections"]]
        self.assertEqual(roles.count("rehook"), 2)
        self.assertEqual([s["block"] for s in script["sections"]
                          if s["role"] == "body"], [1, 2])

    def test_duplicate_single_roles_and_misplaced_lead_magnet_rejected(self):
        with self.assertRaises(ValidationError):
            normalize_script({"sections": [
                {"role": "hook", "narration": "Hook one."},
                {"role": "hook", "narration": "Hook two."},
                {"role": "body", "narration": "Body text."},
            ]})
        with self.assertRaises(ValidationError):
            normalize_script({"sections": [
                {"role": "hook", "narration": "Hook text.",
                 "lead_magnet": {"offer": "Free thing"}},
                {"role": "body", "narration": "Body text."},
            ]})

    def test_assemble_offsets_heard_captions_across_gaps(self):
        script = normalize_script(SCRIPT)
        results = [{"duration": 2.0, "captions": [[0.2, 1.5, "heard"]]}
                   for _ in script["sections"]]
        assembled = assemble(script["sections"], results)
        starts = [b["start"] for b in assembled["boundaries"]]
        self.assertEqual(starts[0], 0.0)
        self.assertTrue(all(b > a for a, b in zip(starts, starts[1:])))
        caption_starts = [c[0] for c in assembled["captions"]]
        self.assertTrue(all(b > a for a, b in zip(caption_starts, caption_starts[1:])))
        self.assertGreater(assembled["duration"], 7 * 2.0)

    def test_assemble_flags_estimated_captions(self):
        script = normalize_script(SCRIPT)
        results = [{"duration": 2.0, "captions": []} for _ in script["sections"]]
        assembled = assemble(script["sections"], results)
        self.assertTrue(assembled["captions"])
        self.assertTrue(any("estimated" in w for w in assembled["warnings"]))


class TestScriptPlan(unittest.TestCase):
    def setUp(self):
        self.orch = ZeroOrchestrator(_FakeProviders())

    def test_script_option_lands_on_script_task(self):
        _, specs, _ = self.orch.plan("Scripted short", kind="short",
                                     options={"script": SCRIPT})
        script_task = next(s for s in specs if s.key == "script")
        self.assertIn("script", script_task.params)
        self.assertIn("scripted", script_task.name)

    def test_script_and_plain_narration_conflict_rejected(self):
        with self.assertRaises(ValidationError):
            self.orch.plan("x", kind="short",
                           options={"script": SCRIPT, "narration_text": "hi"})

    def test_script_allowed_for_education_rejected_elsewhere(self):
        # Education accepts a structured script alongside its lesson task
        # (Phase 21); narration_text stays short-only.
        _, specs, _ = self.orch.plan("x", kind="education", options={"script": SCRIPT})
        keys = [s.key for s in specs]
        self.assertIn("education", keys)
        self.assertIn("script", keys)
        for kind in ("music", "architecture", "character", "custom"):
            with self.assertRaises(ValidationError):
                self.orch.plan("x", kind=kind, options={"script": SCRIPT})


class TestCardsAndBackgrounds(unittest.TestCase):
    def test_all_card_kinds_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for kind in ("hook", "lockin", "rehook", "closing", "cta"):
                path = render_card(
                    kind, root / f"{kind}.png", palette="creator_vivid",
                    width=360, height=640, text="Big Promise Here",
                    steps=["Plan it", "Film it"], offer="Free checklist",
                    keyword="PLAN", url="[add your link]")
                with Image.open(path) as image:
                    self.assertEqual(image.size, (360, 640))

    def test_make_cards_skips_body_and_uses_boundaries(self):
        script = normalize_script(SCRIPT)
        results = [{"duration": 2.0, "captions": []} for _ in script["sections"]]
        boundaries = assemble(script["sections"], results)["boundaries"]
        with tempfile.TemporaryDirectory() as tmp:
            overlays = make_cards(boundaries, Path(tmp), palette="cinematic",
                                  width=360, height=640)
            roles = [o["role"] for o in overlays]
            self.assertNotIn("body", roles)
            self.assertEqual(roles[0], "hook")
            self.assertEqual(roles[-1], "cta")
            self.assertTrue(all(Path(o["png"]).is_file() for o in overlays))
            cta = overlays[-1]
            self.assertEqual(cta["end"],
                             [b for b in boundaries if b["role"] == "cta"][0]["end"])

    def test_backgrounds_never_look_like_bars(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for palette in ("creator_vivid", "cinematic", "clean_light"):
                for recipe in ("gradient", "shapes"):
                    bg = generate_background(root / f"bg_{palette}_{recipe}.png",
                                             palette=palette, recipe=recipe,
                                             width=360, height=640, seed=3)
                    image = np.asarray(Image.open(bg["path"]).convert("RGB"))
                    edges = bars(image)
                    self.assertFalse(edges["letterbox"] or edges["pillarbox"],
                                     (palette, recipe, edges))

    def test_photo_background_and_animation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photo = root / "photo.png"
            Image.new("RGB", (800, 600), (200, 120, 60)).save(photo)
            bg = generate_background(root / "bg.png", palette="creator_vivid",
                                     recipe="photo", source=photo,
                                     width=360, height=640)
            self.assertTrue(Path(bg["path"]).is_file())
            clip = animate_background(bg["path"], root / "bg.mp4", seconds=2,
                                      width=360, height=640)
            info = probe(clip)
            self.assertTrue(info["ok"] and info["has_video"] and info["has_audio"], info)
            self.assertAlmostEqual(info["duration"], 2.0, delta=0.6)

    def test_unknown_palette_rejected(self):
        with self.assertRaises(ValidationError):
            get_palette("neon-mud")


class TestRendererOverlays(unittest.TestCase):
    def test_build_filters_emits_timed_overlay(self):
        spec = ShortSpec(duration=4.0, width=360, height=640)
        filters, extras, _ = build_filters(
            {"width": 720, "height": 1280}, spec, title_png=None, ass_name=None,
            source_audio=True, music=None,
            overlays=[(Path("card.png"), 1.0, 2.5)])
        self.assertIn("between(t,1.000,2.500)", filters)
        self.assertIn("card.png", extras)

    def test_render_shows_card_at_its_time_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = _make_clip(root / "src.mp4", seconds=3)
            card = render_card("rehook", root / "card.png", palette="creator_vivid",
                               width=360, height=640, text="WAIT FOR IT")
            out = root / "out.mp4"
            report = render_short(source, out, ShortSpec(
                duration=3.0, width=360, height=640, preset="ultrafast", crf=30,
                overlays=[{"png": str(card), "start": 0.5, "end": 2.5,
                           "role": "rehook"}]))
            self.assertTrue(report["duration_ok"], report)
            frames = sample_frames(out, count=6, width=360)
            self.assertTrue(frames)
            accent = np.array(get_palette("creator_vivid")["accent_rgb"], dtype=np.int16)
            hits = 0
            for timestamp, frame in frames:
                if 0.5 <= timestamp <= 2.5:
                    band = frame[int(640 * 0.36):int(640 * 0.62)]
                    delta = np.abs(band.astype(np.int16) - accent)
                    hits += int((delta.max(axis=2) < 60).sum())
            self.assertGreater(hits, 50)


class TestNarrateScriptStudio(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.studio = ZeroStudio.open(Path(self.tmp.name))
        # Swap in deterministic providers after open (same wiring point).
        self.studio.studios.get("story").providers = _FakeProviders()
        self.project = self.studio.create_project("Scripted Narration")

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_scripted_narration_assembles_with_boundaries(self):
        story = self.studio.studios.get("story")
        result = story.narrate_script(self.project["id"], SCRIPT)
        audio = Path(result["audio"])
        self.assertTrue(audio.is_file())
        self.assertEqual(len(result["sections"]), 7)
        starts = [s["start"] for s in result["sections"]]
        self.assertTrue(all(b > a for a, b in zip(starts, starts[1:])))
        self.assertGreater(result["duration"], 7.0)  # 7 × 1 s + gaps
        self.assertTrue(result["captions"])
        last_caption_start = result["captions"][-1][0]
        self.assertGreater(last_caption_start, 3.0)  # offset past earlier sections
        root = Path(self.studio.projects.get(self.project["id"]).root)
        self.assertTrue((root / "script.json").is_file())


class TestCharacterQualityPresets(unittest.TestCase):
    def test_smooth_supersampled_render_differs_and_covers(self):
        mesh = box((0, 0, 0), (1.2, 1.6, 1.2), (200, 60, 90))
        flat = Renderer(120, 120).render(mesh)
        smooth = Renderer(120, 120, smooth=True, specular=0.3, rim=0.35,
                          fill=0.25, supersample=2).render(mesh)
        self.assertEqual(flat.shape, smooth.shape)
        self.assertGreater((smooth[..., 3] > 16).mean(), 0.05)
        self.assertGreater(np.abs(smooth.astype(int) - flat.astype(int)).mean(), 1.0)

    def test_contact_shadow_alpha_stays_below_validator_mask(self):
        mesh = box((0, 0, 0), (1.0, 1.4, 1.0), (120, 120, 200))
        rgba = Renderer(120, 160, contact_shadow=True, outline=0).render(mesh)
        # Bottom-left corner is outside the box silhouette: only shadow there.
        corner_alpha = rgba[int(160 * 0.93):, :24, 3]
        self.assertGreater(int(corner_alpha.max()), 0)
        self.assertLessEqual(int(corner_alpha.max()), 64)

    def test_final_preset_manifest_records_quality(self):
        spec = quality_spec(CharacterSpec(), "final")
        self.assertEqual(spec.supersample, 2)
        self.assertTrue(spec.smooth_shading)
        with tempfile.TemporaryDirectory() as tmp:
            manifest = write_sprite_sheet(spec, Path(tmp) / "sprites", frames=2,
                                          width=180, height=320)
            self.assertEqual(manifest["quality"]["supersample"], 2)
            self.assertTrue(Path(manifest["frame_paths"][0]).is_file())


@unittest.skipUnless(_tts_available() and _stt_available(),
                     "needs SAPI TTS and a cached faster-whisper model")
class TestScriptedWorkflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root)
        self.project = self.studio.create_project("Scripted Short")

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_short_with_script_background_and_cards_end_to_end(self):
        base = _make_clip(self.root / "source" / "base.mp4", seconds=20)
        self.studio.import_media(self.project["id"], str(base), license="owned")
        script = {
            "sections": [
                {"role": "hook", "narration": "Stop scrolling. This plan saves your weekends.",
                 "onscreen": "Stop scrolling!"},
                {"role": "lockin", "narration": "In this short: plan, film, and publish."},
                {"role": "body", "narration": "First, plan the whole video on paper before filming."},
                {"role": "rehook", "narration": "But step two saves the real money."},
                {"role": "body", "narration": "Second, film with what you already own at home."},
                {"role": "cta", "narration": "Grab the free weekend checklist tonight.",
                 "lead_magnet": {"offer": "Free weekend planning checklist",
                                 "keyword": "PLAN", "url": "example.invalid/checklist"}},
            ]
        }
        report = self.studio.run(
            self.project["id"], "Scripted weekend planning short", kind="short",
            options={
                "publish": False,
                "script": script,
                "character_frames": 10,
                "character_quality": "draft",
                "video": {"title": "Weekend Plan", "width": 540, "height": 960,
                          "palette": "creator_vivid",
                          "background": {"recipe": "gradient", "seed": 11}},
            },
            timeout=1200,
        )
        self.assertEqual(report["workflow"]["status"], "Completed",
                         f"{report.get('errors')}")
        tasks = {t["key"]: t for t in report["tasks"]}

        narration = tasks["script"]["output"]["narration"]
        self.assertEqual(len(narration["sections"]), 6)
        self.assertTrue(Path(narration["audio"]).is_file())
        self.assertGreaterEqual(len(narration["captions"]), 4)

        video = tasks["video"]["output"]
        self.assertTrue(video["background"]["video"])
        self.assertGreaterEqual(len(video["overlays"]), 3)
        roles = [o["role"] for o in video["overlays"]]
        self.assertIn("hook", roles)
        self.assertIn("cta", roles)

        final = Path(tasks["animation"]["output"]["video"])
        self.assertTrue(final.is_file())
        self.assertTrue(Path(str(final).replace(".mp4", ".srt")).is_file())
        self.assertEqual(tasks["animation"]["output"]["presence"]["verdict"], "PASS")
        self.assertEqual(tasks["quality"]["output"]["verdict"], "PASS")


if __name__ == "__main__":
    unittest.main()
