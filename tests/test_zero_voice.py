"""Voice provider tests: Windows SAPI TTS + faster-whisper STT.

Deterministic tests (registration, routing, honest refusal) always run.
Real synthesis/transcription tests run only when the providers report
available on this machine — a Windows box with SAPI voices and the cached
``tiny.en`` model — and otherwise skip rather than fake a pass.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from zero.app import ZeroStudio
from zero.core.config import ZeroConfig
from zero.errors import ProviderUnavailable, ValidationError
from zero.providers import ZeroModelManager
from zero.providers.base import (
    Capability,
    FasterWhisperProvider,
    PiperProvider,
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
        self.assertIn("piper_tts", by_id)
        self.assertIn("tts", by_id["piper_tts"]["capabilities"])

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


class TestPiperProviderOptIn(unittest.TestCase):
    """Piper neural TTS provider: code-only slice, no downloads.

    ZERO never installs Piper or voice models, so readiness is reported
    honestly from what is already on disk: a piper executable (explicit
    ``binary``/ZERO_PIPER_BIN/PATH) plus an existing .onnx voice file
    (explicit ``voice_path``/ZERO_PIPER_VOICE). Synthesis is exercised
    with a faked subprocess so tests stay deterministic everywhere.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.fake_bin = self.root / "piperfake"
        self.fake_bin.write_bytes(b"fake")
        self.voice = self.root / "en_US-test-medium.onnx"
        self.voice.write_bytes(b"ONNXfake")
        env_patcher = mock.patch.dict(
            os.environ, {"ZERO_PIPER_BIN": "", "ZERO_PIPER_VOICE": ""})
        env_patcher.start()
        self.addCleanup(env_patcher.stop)

    def _provider(self, **kwargs):
        kwargs.setdefault("binary", str(self.fake_bin))
        kwargs.setdefault("voice_path", str(self.voice))
        return PiperProvider(**kwargs)

    @staticmethod
    def _fake_run_ok(calls):
        def fake_run(cmd, input=None, **kwargs):
            calls.append((list(cmd), input))
            out = Path(cmd[cmd.index("--output_file") + 1])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"RIFFfake-wav")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return fake_run

    def test_missing_binary_reports_unavailable(self):
        provider = self._provider(binary="definitely-missing-piper-xyz")
        status = provider.status()
        self.assertFalse(status.available)
        self.assertIn("binary not found", status.detail)

    def test_unconfigured_voice_reports_unavailable(self):
        provider = self._provider(voice_path="")
        status = provider.status()
        self.assertFalse(status.available)
        self.assertIn("not configured", status.detail)

    def test_missing_voice_file_reports_unavailable(self):
        provider = self._provider(voice_path=str(self.root / "nope.onnx"))
        status = provider.status()
        self.assertFalse(status.available)
        self.assertIn("voice model not found", status.detail)

    def test_ready_with_local_binary_and_voice(self):
        provider = self._provider()
        status = provider.status()
        self.assertTrue(status.available)
        self.assertIn("piper ready", status.detail)
        self.assertEqual(provider.id, "piper_tts")
        self.assertIn(Capability.TTS, provider.capabilities)
        self.assertTrue(status.local)

    def test_synthesize_refuses_empty_text(self):
        provider = self._provider()
        with self.assertRaises(ProviderUnavailable):
            provider.synthesize_speech("   ", self.root / "speech.wav")

    def test_synthesize_writes_wav_via_stdin(self):
        provider = self._provider()
        out = self.root / "speech.wav"
        calls = []
        with mock.patch("zero.providers.base.subprocess.run",
                        side_effect=self._fake_run_ok(calls)):
            result = provider.synthesize_speech("Hello from Piper.", out)
        self.assertEqual(result, out)
        self.assertEqual(out.read_bytes(), b"RIFFfake-wav")
        cmd, stdin_text = calls[0]
        self.assertEqual(cmd[0], str(self.fake_bin))
        self.assertEqual(cmd[1], "--model")
        self.assertEqual(cmd[2], str(self.voice))
        self.assertEqual(cmd[cmd.index("--output_file") + 1], str(out))
        self.assertEqual(stdin_text, "Hello from Piper.")

    def test_synthesize_failure_raises_honest_error(self):
        provider = self._provider()

        def failing_run(cmd, input=None, **kwargs):
            return subprocess.CompletedProcess(
                cmd, 1, stdout="", stderr="first line\nboom: bad model\n")

        with mock.patch("zero.providers.base.subprocess.run",
                        side_effect=failing_run):
            with self.assertRaises(ProviderUnavailable) as caught:
                provider.synthesize_speech("Hello.", self.root / "speech.wav")
        self.assertIn("boom: bad model", str(caught.exception))

    def test_non_wav_target_converts_via_ffmpeg_helper(self):
        provider = self._provider()
        target = self.root / "speech.mp3"
        calls = []
        converted = []

        def fake_convert(wav_path, target_path):
            converted.append((Path(wav_path), Path(target_path)))
            Path(target_path).write_bytes(Path(wav_path).read_bytes())

        with mock.patch("zero.providers.base.subprocess.run",
                        side_effect=self._fake_run_ok(calls)):
            with mock.patch.object(WindowsSapiProvider, "_convert",
                                   staticmethod(fake_convert)):
                result = provider.synthesize_speech("Convert me.", target)
        self.assertEqual(result, target)
        self.assertEqual(target.read_bytes(), b"RIFFfake-wav")
        self.assertEqual(len(converted), 1)
        wav_used, target_used = converted[0]
        self.assertEqual(wav_used.suffix, ".wav")
        self.assertEqual(target_used, target)

    def test_manager_routes_to_piper_when_selected(self):
        cfg_dir = self.root / "cfg"
        cfg_dir.mkdir()
        config = ZeroConfig.load(cfg_dir).ensure_dirs()
        mgr = ZeroModelManager(config)
        provider = self._provider()
        mgr.register(provider)
        config.set("provider.tts", "piper_tts")
        self.assertIs(mgr.select(Capability.TTS), provider)
        out = self.root / "routed.wav"
        calls = []
        with mock.patch("zero.providers.base.subprocess.run",
                        side_effect=self._fake_run_ok(calls)):
            result = mgr.synthesize("Routed to Piper.", out)
        self.assertEqual(result, out)
        self.assertTrue(out.is_file())
        self.assertEqual(calls[0][1], "Routed to Piper.")


class TestNarrateRoutesToConfiguredPiper(unittest.TestCase):
    """Story-studio narrate() must honor provider.tts = piper_tts.

    Regression coverage for the live scratch production: with Piper
    configured as the TTS route, narration records piper_tts (and the
    text reaches the piper binary on stdin) instead of silently using
    whichever provider happens to be first available.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        fake_bin = self.root / "piperfake"
        fake_bin.write_bytes(b"fake")
        voice = self.root / "en_US-test-medium.onnx"
        voice.write_bytes(b"ONNXfake")
        env_patcher = mock.patch.dict(os.environ, {
            "ZERO_PIPER_BIN": str(fake_bin),
            "ZERO_PIPER_VOICE": str(voice),
        })
        env_patcher.start()
        self.addCleanup(env_patcher.stop)
        self.studio = ZeroStudio.open(self.root)
        self.addCleanup(self.studio.close)
        self.studio.providers.config.set("provider.tts", "piper_tts")
        self.project = self.studio.create_project("Narration Routing")

    def test_narrate_uses_piper_when_configured(self):
        calls = []

        def fake_run(cmd, input=None, **kwargs):
            calls.append((list(cmd), input))
            out = Path(cmd[cmd.index("--output_file") + 1])
            out.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(out), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(8000)
                handle.writeframes(b"\x00\x00" * 400)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        story = self.studio.studios.get("story")
        with mock.patch("zero.providers.base.subprocess.run",
                        side_effect=fake_run):
            result = story.narrate(
                self.project["id"], "Hello from the configured Piper route.")
        self.assertEqual(result["provider"], "piper_tts")
        self.assertEqual(calls[0][1], "Hello from the configured Piper route.")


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
