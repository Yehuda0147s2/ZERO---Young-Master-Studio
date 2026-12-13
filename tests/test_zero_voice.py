"""Voice provider tests: Windows SAPI TTS + faster-whisper STT.

Deterministic tests (registration, routing, honest refusal) always run.
Real synthesis/transcription tests run only when the providers report
available on this machine — a Windows box with SAPI voices and the cached
``tiny.en`` model — and otherwise skip rather than fake a pass.
"""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
import wave
from pathlib import Path

from zero.app import ZeroStudio
from zero.core.config import ZeroConfig
from zero.errors import ProviderUnavailable, ValidationError
from zero.providers import ZeroModelManager
from zero.providers.base import (
    Capability,
    FasterWhisperProvider,
    ProviderStatus,
    WindowsSapiProvider,
)

IS_WINDOWS = sys.platform == "win32"


def _tts_available() -> bool:
    return IS_WINDOWS and WindowsSapiProvider().status().available


def _stt_available() -> bool:
    return FasterWhisperProvider().status().available


class FakeTtsProvider:
    id = "fake_tts"
    capabilities = {"tts"}

    def __init__(self) -> None:
        self.calls: list[str] = []

    def status(self):
        return ProviderStatus(available=True, detail="fake tts ok", local=True)

    def synthesize_speech(self, text, out_path):
        self.calls.append(text)
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_bytes(b"RIFFfake")
        return Path(out_path)

    def describe(self):
        return {"id": self.id, "capabilities": sorted(self.capabilities),
                "available": True, "detail": "fake tts ok"}


class TestVoiceRegistration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = ZeroConfig.load(Path(self.tmp.name)).ensure_dirs()
        self.mgr = ZeroModelManager(self.config)

    def tearDown(self):
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_health_lists_voice_providers(self):
        health = self.mgr.health()
        by_id = {p["id"]: p for p in health["providers"]}
        self.assertIn("windows_sapi", by_id)
        self.assertIn("faster_whisper", by_id)
        self.assertIn("tts", by_id["windows_sapi"]["capabilities"])
        self.assertIn("stt", by_id["faster_whisper"]["capabilities"])

    def test_uncached_stt_model_reports_unavailable(self):
        provider = FasterWhisperProvider(model="definitely-not-cached-xyz")
        status = provider.status()
        self.assertFalse(status.available)
        # With the library installed the refusal is about the uncached
        # model; without it (CI) the provider reports the missing
        # library instead. Either way it must refuse honestly.
        if importlib.util.find_spec("faster_whisper") is None:
            self.assertIn("not installed", status.detail)
        else:
            self.assertIn("not cached", status.detail)

    def test_transcribe_refuses_without_stt_provider(self):
        self.mgr.providers = [p for p in self.mgr.providers if p.id != "faster_whisper"]
        with self.assertRaises(ProviderUnavailable):
            self.mgr.transcribe(Path("whatever.wav"))

    def test_synthesize_refuses_empty_text(self):
        provider = WindowsSapiProvider()
        with self.assertRaises(ProviderUnavailable):
            provider.synthesize_speech("", Path("out.wav"))

    def test_fake_tts_routing(self):
        fake = FakeTtsProvider()
        self.mgr.register(fake)
        self.config.set("provider.tts", "fake_tts")
        out = Path(self.tmp.name) / "fake.wav"
        result = self.mgr.synthesize("hello voice", out)
        self.assertEqual(fake.calls, ["hello voice"])
        self.assertTrue(Path(result).is_file())


@unittest.skipUnless(IS_WINDOWS, "Windows SAPI requires Windows")
class TestSapiTtsReal(unittest.TestCase):
    def setUp(self):
        self.provider = WindowsSapiProvider()
        if not self.provider.status().available:
            self.skipTest(f"SAPI unavailable: {self.provider.status().detail}")
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_voices_listed(self):
        voices = self.provider.list_voices()
        self.assertGreater(len(voices), 0)

    def test_synthesize_produces_real_wav(self):
        out = Path(self.tmp.name) / "speech.wav"
        result = self.provider.synthesize_speech("Hello from Zero studio.", out)
        self.assertTrue(result.is_file())
        self.assertGreater(result.stat().st_size, 10_000)
        with wave.open(str(result), "rb") as handle:
            self.assertGreater(handle.getnframes(), 0)
            self.assertGreater(handle.getframerate(), 0)
        self.assertTrue(self.provider.last_voice)


@unittest.skipUnless(_tts_available() and _stt_available(),
                     "needs SAPI TTS and a cached faster-whisper model")
class TestVoiceRoundTrip(unittest.TestCase):
    def test_speak_then_transcribe_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "roundtrip.wav"
            WindowsSapiProvider().synthesize_speech(
                "Hello from Zero studio. Voice providers are live.", out)
            result = FasterWhisperProvider().transcribe(out)
            self.assertEqual(result["provider"], "faster_whisper")
            self.assertGreater(len(result["segments"]), 0)
            heard = result["text"].lower()
            self.assertIn("hello", heard)
            self.assertIn("zero", heard)


class TestVoiceStudios(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root)
        self.project = self.studio.create_project("Voice Test")

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_narrate_rejects_empty_text(self):
        story = self.studio.studios.get("story")
        with self.assertRaises(ValidationError):
            story.narrate(self.project["id"], "   ")

    def test_transcribe_missing_audio_rejected(self):
        subtitles = self.studio.studios.get("subtitle")
        with self.assertRaises(ValidationError):
            subtitles.transcribe(self.project["id"], self.root / "nope.wav")

    def test_doctor_reports_voice_checks(self):
        doctor = self.studio.doctor()
        checks = {c["check"]: c for c in doctor["checks"]}
        self.assertIn("text_to_speech", checks)
        self.assertIn("speech_to_text", checks)
        if IS_WINDOWS:
            self.assertTrue(checks["text_to_speech"]["ok"])

    @unittest.skipUnless(_tts_available(), "needs SAPI TTS")
    def test_story_narrate_writes_wav_with_duration(self):
        story = self.studio.studios.get("story")
        result = story.narrate(
            self.project["id"], "Narration for the voice test.", name="test_narration")
        wav = Path(result["path"])
        self.assertTrue(wav.is_file())
        self.assertEqual(result["provider"], "windows_sapi")
        self.assertGreater(result["duration"], 0.5)

    @unittest.skipUnless(_tts_available() and _stt_available(),
                         "needs SAPI TTS and a cached faster-whisper model")
    def test_narrate_then_transcribe_captions(self):
        story = self.studio.studios.get("story")
        subtitles = self.studio.studios.get("subtitle")
        narration = story.narrate(
            self.project["id"], "Captions from transcribed narration.", name="cap_src")
        result = subtitles.transcribe(self.project["id"], narration["path"])
        self.assertGreaterEqual(result["count"], 1)
        self.assertTrue(Path(result["srt"]).is_file())
        self.assertTrue(Path(result["ass"]).is_file())
        self.assertIn("caption", result["text"].lower())


class TestVoiceCliAndWeb(unittest.TestCase):
    def test_cli_parses_speak_and_transcribe(self):
        from zero.cli import build_parser

        parser = build_parser()
        speak = parser.parse_args(["speak", "hello", "--out", "x.wav", "--rate", "2"])
        self.assertEqual(speak.command, "speak")
        self.assertEqual(speak.out, "x.wav")
        self.assertEqual(speak.rate, 2)
        transcribe = parser.parse_args(["transcribe", "a.wav"])
        self.assertEqual(transcribe.command, "transcribe")
        self.assertEqual(transcribe.project, "")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.studio = ZeroStudio.open(Path(self.tmp.name))
        self.project = self.studio.create_project("Voice Web")
        from zero.web.app import create_app

        self.client = create_app(self.studio).test_client()

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_speak_route_rejects_empty_text(self):
        resp = self.client.post("/api/voice/speak", json={
            "project_id": self.project["id"], "text": ""})
        self.assertEqual(resp.status_code, 400)

    def test_transcribe_route_rejects_outside_data_dir(self):
        resp = self.client.post("/api/voice/transcribe", json={
            "project_id": self.project["id"],
            "path": r"C:\Windows\Media\Alarm01.wav"})
        self.assertEqual(resp.status_code, 404)

    @unittest.skipUnless(_tts_available(), "needs SAPI TTS")
    def test_speak_route_synthesises_into_project(self):
        resp = self.client.post("/api/voice/speak", json={
            "project_id": self.project["id"],
            "text": "Web voice route check.", "name": "web_check"})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        body = resp.get_json()
        self.assertTrue(Path(body["path"]).is_file())
        self.assertEqual(body["provider"], "windows_sapi")

    def test_dashboard_has_voice_card(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("Voice (offline)", html)
        self.assertIn('data-action="speakVoice"', html)
        js = self.client.get("/dashboard.js").get_data(as_text=True)
        self.assertIn("speakVoice()", js)


if __name__ == "__main__":
    unittest.main()
