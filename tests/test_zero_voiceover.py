"""Voiceover-led short tests: narration option -> script -> renderer.

The plan and renderer tests are deterministic (synthetic tone WAVs).
The end-to-end workflow test speaks real narration via SAPI and hears it
back via faster-whisper, so it runs only when both providers report
available — and still asserts the character-in-export validator and the
quality gate, exactly like every other short.
"""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from zero.app import ZeroStudio
from zero.core.media import ffmpeg_path, probe
from zero.errors import ValidationError
from zero.orchestrator import ZeroOrchestrator
from zero.providers.base import FasterWhisperProvider, WindowsSapiProvider
from zero.render_video import ShortSpec, build_filters, render_short


def _tts_available() -> bool:
    return WindowsSapiProvider().status().available


def _stt_available() -> bool:
    return FasterWhisperProvider().status().available


def _make_clip(path: Path, seconds: int = 8) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc2=size=720x1280:rate=30:duration={seconds}",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=%d" % seconds,
        "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", str(path),
    ], check=True, timeout=180)
    return path


def _make_tone(path: Path, seconds: int = 2, freq: int = 660) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}",
        "-c:a", "pcm_s16le", str(path),
    ], check=True, timeout=120)
    return path


class _FakeProviders:
    def select(self, capability):  # only touched for model plans
        raise AssertionError("deterministic planning must not select providers")


class TestNarrationPlan(unittest.TestCase):
    def setUp(self):
        self.orch = ZeroOrchestrator(_FakeProviders())

    def test_short_plan_carries_narration_on_script_task(self):
        _, specs, _ = self.orch.plan(
            "Voice led short", kind="short",
            options={"narration_text": "Welcome to Zero.", "narration_rate": 1})
        script = next(s for s in specs if s.key == "script")
        self.assertEqual(script.params["narration_text"], "Welcome to Zero.")
        self.assertEqual(script.params["narration_rate"], 1)
        self.assertIn("narration", script.name)

    def test_short_plan_without_narration_is_unchanged(self):
        _, specs, _ = self.orch.plan("Plain short", kind="short")
        script = next(s for s in specs if s.key == "script")
        self.assertNotIn("narration_text", script.params)
        self.assertNotIn("narration_audio", script.params)
        self.assertEqual(script.name, "Write story outline")

    def test_narration_rejected_for_non_short_kinds(self):
        for kind in ("education", "music", "character", "architecture"):
            with self.assertRaises(ValidationError, msg=kind):
                self.orch.plan("x", kind=kind, options={"narration_text": "hi"})


class TestRendererVoiceover(unittest.TestCase):
    def test_build_filters_pads_and_trims_voiceover(self):
        info = {"width": 720, "height": 1280}
        spec = ShortSpec(duration=3.0, width=360, height=640)
        filters, extras, _ = build_filters(
            info, spec, title_png=None, ass_name=None,
            source_audio=True, music=None, voiceover=Path("voice.wav"))
        self.assertIn("apad", filters)
        self.assertIn("atrim=0:3.000", filters)
        self.assertIn("voice.wav", extras)

    def test_render_with_voiceover_replaces_source_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = _make_clip(root / "src.mp4", seconds=3)
            voice = _make_tone(root / "voice.wav", seconds=2)  # shorter than clip
            out = root / "out.mp4"
            report = render_short(source, out, ShortSpec(
                title="VO Test", duration=3.0, width=360, height=640,
                preset="ultrafast", crf=30, voiceover=str(voice),
                captions=[(0.2, 1.5, "spoken words")]))
            self.assertTrue(out.is_file())
            self.assertTrue(report["duration_ok"], report)
            self.assertTrue(report["media"]["has_audio"])
            self.assertEqual(report["spec"]["voiceover"], str(voice))
            self.assertTrue(Path(report["sidecar_srt"]).is_file())

    def test_render_voiceover_with_music_bed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = _make_clip(root / "src.mp4", seconds=3)
            voice = _make_tone(root / "voice.wav", seconds=3, freq=660)
            music = _make_tone(root / "music.wav", seconds=3, freq=220)
            out = root / "out.mp4"
            report = render_short(source, out, ShortSpec(
                duration=3.0, width=360, height=640, preset="ultrafast",
                crf=30, voiceover=str(voice), music=str(music)))
            self.assertTrue(report["duration_ok"], report)
            self.assertTrue(report["media"]["has_audio"])

    def test_missing_voiceover_file_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = _make_clip(Path(tmp) / "src.mp4", seconds=2)
            with self.assertRaises(FileNotFoundError):
                render_short(source, Path(tmp) / "out.mp4", ShortSpec(
                    duration=2.0, width=360, height=640,
                    voiceover=str(Path(tmp) / "nope.wav")))


class TestNarrateWithCaptionsStudio(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.studio = ZeroStudio.open(Path(self.tmp.name))
        self.project = self.studio.create_project("Narration Captions")

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_supplied_audio_path_is_adopted(self):
        tone = _make_tone(Path(self.tmp.name) / "tone.wav", seconds=2)
        story = self.studio.studios.get("story")
        result = story.narrate_with_captions(
            self.project["id"], audio_path=str(tone))
        self.assertEqual(result["audio"], str(tone))
        self.assertIn("captions", result)
        self.assertGreater(result["duration"], 1.0)

    def test_neither_text_nor_audio_rejected(self):
        story = self.studio.studios.get("story")
        with self.assertRaises(ValidationError):
            story.narrate_with_captions(self.project["id"])

    @unittest.skipUnless(_tts_available() and _stt_available(),
                         "needs SAPI TTS and a cached faster-whisper model")
    def test_text_mode_hears_itself(self):
        story = self.studio.studios.get("story")
        result = story.narrate_with_captions(
            self.project["id"], text="Narration captions from spoken words.")
        self.assertTrue(Path(result["audio"]).is_file())
        self.assertGreaterEqual(len(result["captions"]), 1)
        self.assertIn("narration", result["text"].lower())


@unittest.skipUnless(_tts_available() and _stt_available(),
                     "needs SAPI TTS and a cached faster-whisper model")
class TestVoiceoverWorkflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root)
        self.project = self.studio.create_project("Voiceover Short")

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_short_with_narration_text_end_to_end(self):
        base = _make_clip(self.root / "source" / "base.mp4", seconds=8)
        self.studio.import_media(self.project["id"], str(base), license="owned")

        report = self.studio.run(
            self.project["id"],
            "Voiceover led short",
            kind="short",
            options={
                "publish": False,
                "narration_text": "Welcome to the voiceover short. "
                                  "Zero speaks, captions follow the voice.",
                "video": {"title": "Voiceover Short"},
                "character_frames": 15,
            },
            timeout=900,
        )
        self.assertEqual(report["workflow"]["status"], "Completed",
                         f"{report.get('errors')}")
        tasks = {t["key"]: t for t in report["tasks"]}

        narration = tasks["script"]["output"]["narration"]
        self.assertTrue(Path(narration["audio"]).is_file())
        self.assertGreaterEqual(len(narration["captions"]), 1)
        heard = narration["text"].lower()
        self.assertIn("welcome", heard)
        self.assertIn("voice", heard)  # whisper may hear "voice over" as two words

        video = tasks["video"]["output"]
        self.assertEqual(video["voiceover"], narration["audio"])
        self.assertTrue(video["media"]["has_audio"])
        self.assertEqual(video["spec"]["voiceover"], narration["audio"])
        self.assertGreater(len(video["spec"]["captions"]), 0)

        final = Path(tasks["animation"]["output"]["video"])
        self.assertTrue(final.is_file())
        info = probe(final)
        self.assertTrue(info["ok"] and info["has_audio"])
        # The hard rules still hold with a voiceover track present.
        self.assertEqual(tasks["animation"]["output"]["presence"]["verdict"], "PASS")
        self.assertEqual(tasks["quality"]["output"]["verdict"], "PASS")


if __name__ == "__main__":
    unittest.main()
