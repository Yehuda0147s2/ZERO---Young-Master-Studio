"""Provider-independent model layer.

Adapters are thin: detect, describe, and call. The manager decides which one to
use for a task. Nothing here pretends a model exists — :meth:`Provider.status`
reports the real reason a provider is unavailable.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import ProviderUnavailable


class Capability:
    TEXT = "text"
    STRUCTURED = "structured"
    IMAGE = "image"
    VIDEO = "video"
    TTS = "tts"
    STT = "stt"
    ALL = (TEXT, STRUCTURED, IMAGE, VIDEO, TTS, STT)


@dataclass
class ProviderStatus:
    available: bool
    detail: str
    local: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {"available": self.available, "detail": self.detail, "local": self.local}


@dataclass
class Provider:
    """Base adapter. Subclasses implement what they can actually do."""

    id: str = "base"
    label: str = "Provider"
    kind: str = "local"
    capabilities: tuple[str, ...] = ()
    model: str = ""
    notes: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------------ status
    def status(self) -> ProviderStatus:
        return ProviderStatus(False, "not configured", self.kind == "local")

    # ------------------------------------------------------------------ text
    def generate_text(self, prompt: str, *, system: str = "", max_tokens: int = 800) -> str:
        raise ProviderUnavailable(f"{self.label} cannot generate text")

    def generate_structured(
        self, prompt: str, schema_hint: str = "", *, system: str = ""
    ) -> dict[str, Any] | None:
        raise ProviderUnavailable(f"{self.label} cannot generate structured output")

    # ------------------------------------------------------------------ media
    def synthesize_speech(self, text: str, out_path: Path) -> Path:
        raise ProviderUnavailable(f"{self.label} cannot synthesize speech")

    def transcribe(self, audio_path: Path) -> dict[str, Any]:
        raise ProviderUnavailable(f"{self.label} cannot transcribe audio")

    def generate_image(self, prompt: str, out_path: Path) -> Path:
        raise ProviderUnavailable(f"{self.label} cannot generate images")

    # ------------------------------------------------------------------ describe
    def describe(self) -> dict[str, Any]:
        status = self.status()
        return {
            "id": self.id,
            "label": self.label,
            "kind": self.kind,
            "model": self.model,
            "capabilities": list(self.capabilities),
            "available": status.available,
            "detail": status.detail,
            "local": status.local,
            "notes": self.notes,
            "meta": self.meta,
        }


def _http_json(
    url: str,
    payload: dict[str, Any] | None = None,
    *,
    timeout: float = 3.0,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST" if payload is not None else "GET",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read().decode("utf-8", "replace")
    try:
        return json.loads(body)
    except ValueError:
        return {"_raw": body}


class OllamaProvider(Provider):
    """Local Ollama daemon. Only reports available when it answers."""

    def __init__(self, base_url: str = "http://127.0.0.1:11434", model: str = "") -> None:
        super().__init__(
            id="ollama",
            label="Ollama (local)",
            kind="local",
            capabilities=(Capability.TEXT, Capability.STRUCTURED),
            model=model,
        )
        self.base_url = base_url.rstrip("/")

    def _models(self, timeout: float = 1.0) -> list[str]:
        try:
            data = _http_json(f"{self.base_url}/api/tags", timeout=timeout)
        except (urllib.error.URLError, OSError, TimeoutError, ValueError):
            return []
        return [m.get("name", "") for m in data.get("models", []) if m.get("name")]

    def status(self) -> ProviderStatus:
        models = self._models()
        if not models:
            return ProviderStatus(False, f"no response from {self.base_url}", True)
        if self.model and self.model not in models:
            return ProviderStatus(False, f"model {self.model!r} not installed ({len(models)} available)", True)
        return ProviderStatus(True, f"{len(models)} model(s) ready", True)

    def generate_text(self, prompt: str, *, system: str = "", max_tokens: int = 800) -> str:
        models = self._models()
        if not models:
            raise ProviderUnavailable("Ollama is not reachable")
        model = self.model or models[0]
        payload = {
            "model": model,
            "prompt": prompt,
            "system": system,
            "stream": False,
            "options": {"num_predict": max_tokens},
        }
        try:
            data = _http_json(f"{self.base_url}/api/generate", payload, timeout=120.0)
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise ProviderUnavailable(f"Ollama request failed: {exc}") from exc
        text = (data.get("response") or "").strip()
        if not text:
            raise ProviderUnavailable("Ollama returned an empty response")
        return text


class OpenAICompatibleProvider(Provider):
    """Any OpenAI-compatible HTTP endpoint, configured by environment.

    The key is read from the environment and never written to logs, events or
    the database.
    """

    def __init__(self) -> None:
        base = os.environ.get("ZERO_OPENAI_BASE_URL", "").rstrip("/")
        key = os.environ.get("ZERO_OPENAI_API_KEY", "")
        model = os.environ.get("ZERO_OPENAI_MODEL", "gpt-4o-mini")
        super().__init__(
            id="openai_compatible",
            label="OpenAI-compatible API",
            kind="remote",
            capabilities=(Capability.TEXT, Capability.STRUCTURED),
            model=model if base and key else "",
        )
        self.base_url = base
        self._key = key

    def status(self) -> ProviderStatus:
        if not self.base_url:
            return ProviderStatus(False, "ZERO_OPENAI_BASE_URL is not set", False)
        if not self._key:
            return ProviderStatus(False, "ZERO_OPENAI_API_KEY is not set", False)
        return ProviderStatus(True, f"configured for {self.base_url}", False)

    def generate_text(self, prompt: str, *, system: str = "", max_tokens: int = 800) -> str:
        if not (self.base_url and self._key):
            raise ProviderUnavailable("OpenAI-compatible API is not configured")
        payload = {
            "model": self.model,
            "messages": [m for m in (
                {"role": "system", "content": system} if system else None,
                {"role": "user", "content": prompt},
            ) if m],
            "max_tokens": max_tokens,
        }
        try:
            data = _http_json(
                f"{self.base_url}/chat/completions",
                payload,
                timeout=120.0,
                headers={"Authorization": f"Bearer {self._key}"},
            )
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise ProviderUnavailable(f"API request failed: {type(exc).__name__}") from exc
        choices = data.get("choices") or []
        text = (choices[0].get("message", {}).get("content", "") if choices else "").strip()
        if not text:
            raise ProviderUnavailable("API returned an empty response")
        return text


class LlamaCppProvider(Provider):
    """A llama.cpp HTTP server (``llama-server``) if one is running."""

    def __init__(self, base_url: str = "") -> None:
        base = base_url or os.environ.get("ZERO_LLAMACPP_URL", "")
        super().__init__(
            id="llamacpp",
            label="llama.cpp server",
            kind="local",
            capabilities=(Capability.TEXT,),
            model=os.environ.get("ZERO_LLAMACPP_MODEL", ""),
        )
        self.base_url = base.rstrip("/")

    def status(self) -> ProviderStatus:
        if not self.base_url:
            return ProviderStatus(False, "ZERO_LLAMACPP_URL is not set", True)
        try:
            _http_json(f"{self.base_url}/health", timeout=0.8)
            return ProviderStatus(True, f"responding at {self.base_url}", True)
        except (urllib.error.URLError, OSError, TimeoutError, ValueError):
            return ProviderStatus(False, f"no response from {self.base_url}", True)

    def generate_text(self, prompt: str, *, system: str = "", max_tokens: int = 800) -> str:
        if not self.base_url:
            raise ProviderUnavailable("llama.cpp server URL is not configured")
        payload = {"prompt": f"{system}\n\n{prompt}" if system else prompt, "n_predict": max_tokens}
        try:
            data = _http_json(f"{self.base_url}/completion", payload, timeout=120.0)
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise ProviderUnavailable(f"llama.cpp request failed: {exc}") from exc
        text = (data.get("content") or "").strip()
        if not text:
            raise ProviderUnavailable("llama.cpp returned an empty response")
        return text


class WindowsSapiProvider(Provider):
    """Offline text-to-speech via the Windows ``System.Speech`` voices (SAPI).

    No pip package and no network: synthesis runs in a child PowerShell
    (``powershell.exe`` preferred, ``pwsh`` as fallback) and writes a WAV.
    The spoken text travels through a temp file + environment variables, never
    through command-line interpolation, so quotes in the text cannot break
    out of the script. Only installed system voices are used — ZERO never
    clones or imitates a person's voice.
    """

    def __init__(self, *, voice: str = "", rate: int | None = None) -> None:
        super().__init__(
            id="windows_sapi",
            label="Windows SAPI voices (offline TTS)",
            kind="local",
            capabilities=(Capability.TTS,),
            model=voice or os.environ.get("ZERO_TTS_VOICE", ""),
            notes="System voices only; no voice cloning. Voice via ZERO_TTS_VOICE, rate via ZERO_TTS_RATE.",
        )
        self.voice = voice or os.environ.get("ZERO_TTS_VOICE", "")
        raw_rate = os.environ.get("ZERO_TTS_RATE", "")
        try:
            self.rate = rate if rate is not None else (int(raw_rate) if raw_rate else 0)
        except ValueError:
            self.rate = 0
        self.rate = max(-10, min(10, self.rate))
        self._status_cache: ProviderStatus | None = None
        self._voices_cache: list[str] | None = None
        self.last_voice: str = ""

    # ------------------------------------------------------------------ probe
    def _powershell(self) -> str:
        return shutil.which("powershell") or shutil.which("pwsh") or ""

    def list_voices(self, *, timeout: float = 20.0) -> list[str]:
        """Installed SAPI voice names (cached after the first probe)."""
        if self._voices_cache is not None:
            return list(self._voices_cache)
        exe = self._powershell()
        if sys.platform != "win32" or not exe:
            self._voices_cache = []
            return []
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name }; "
            "$s.Dispose()"
        )
        try:
            proc = subprocess.run(
                [exe, "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, text=True, timeout=timeout,
            )
            voices = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        except (OSError, subprocess.TimeoutExpired):
            voices = []
        self._voices_cache = voices
        return list(voices)

    def status(self) -> ProviderStatus:
        if self._status_cache is not None:
            return self._status_cache
        if sys.platform != "win32":
            self._status_cache = ProviderStatus(False, "Windows SAPI is only available on Windows", True)
            return self._status_cache
        if not self._powershell():
            self._status_cache = ProviderStatus(False, "powershell/pwsh not found on PATH", True)
            return self._status_cache
        voices = self.list_voices()
        if not voices:
            self._status_cache = ProviderStatus(False, "no System.Speech voices responded", True)
        elif self.voice and self.voice not in voices:
            self._status_cache = ProviderStatus(
                False, f"voice {self.voice!r} is not installed ({len(voices)} available)", True)
        else:
            self._status_cache = ProviderStatus(
                True, f"{len(voices)} installed voice(s): {', '.join(voices[:4])}", True)
        return self._status_cache

    # ------------------------------------------------------------------ synth
    def synthesize_speech(self, text: str, out_path: Path) -> Path:
        if not (text or "").strip():
            raise ProviderUnavailable("no text supplied for speech synthesis")
        status = self.status()
        if not status.available:
            raise ProviderUnavailable(f"Windows SAPI TTS unavailable: {status.detail}")
        exe = self._powershell()
        target = Path(out_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "if ($env:ZERO_TTS_VOICE) { try { $s.SelectVoice($env:ZERO_TTS_VOICE) } catch { Write-Error $_; exit 3 } }; "
            "$s.Rate = [int]$env:ZERO_TTS_RATE; "
            "$s.SetOutputToWaveFile($env:ZERO_TTS_OUT); "
            "$speakText = Get-Content -Raw -Encoding UTF8 $env:ZERO_TTS_TEXT_FILE; "
            "$s.Speak($speakText); "
            "$s.Voice.Name | Set-Content -Encoding UTF8 $env:ZERO_TTS_VOICE_OUT; "
            "$s.Dispose()"
        )
        with tempfile.TemporaryDirectory(prefix="zero-tts-") as tmp:
            work = Path(tmp)
            text_file = work / "text.txt"
            text_file.write_text(text, encoding="utf-8")
            voice_out = work / "voice.txt"
            wav_path = target if target.suffix.lower() == ".wav" else work / "speech.wav"
            env = dict(os.environ)
            env.update({
                "ZERO_TTS_TEXT_FILE": str(text_file),
                "ZERO_TTS_OUT": str(wav_path),
                "ZERO_TTS_VOICE": self.voice,
                "ZERO_TTS_RATE": str(self.rate),
                "ZERO_TTS_VOICE_OUT": str(voice_out),
            })
            try:
                proc = subprocess.run(
                    [exe, "-NoProfile", "-NonInteractive", "-Command", script],
                    capture_output=True, text=True, timeout=180, env=env,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise ProviderUnavailable(f"Windows SAPI synthesis failed: {exc}") from exc
            if proc.returncode != 0 or not wav_path.is_file() or wav_path.stat().st_size == 0:
                tail = ((proc.stderr or "") + (proc.stdout or "")).strip().splitlines()
                detail = tail[-1] if tail else "no output produced"
                raise ProviderUnavailable(f"Windows SAPI synthesis failed: {detail}")
            if voice_out.is_file():
                self.last_voice = voice_out.read_text(encoding="utf-8-sig").strip()
            if wav_path != target:
                self._convert(wav_path, target)
        return target

    @staticmethod
    def _convert(wav_path: Path, target: Path) -> None:
        from ..core.media import ffmpeg_path

        proc = subprocess.run(
            [ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
             "-i", str(wav_path), str(target)],
            capture_output=True, text=True, timeout=180,
        )
        if proc.returncode != 0 or not target.is_file():
            tail = (proc.stderr or "ffmpeg conversion failed").strip().splitlines()
            raise ProviderUnavailable(f"speech written as WAV but conversion to {target.suffix} failed: "
                                      f"{tail[-1] if tail else 'unknown error'}")


class PiperProvider(Provider):
    """Offline neural TTS via a locally installed Piper binary (opt-in).

    ZERO never downloads Piper or voice models: the provider only reports
    available when a ``piper`` executable is on PATH (or ``ZERO_PIPER_BIN``
    points at one) *and* a voice model is configured via
    ``ZERO_PIPER_VOICE`` (path to a ``.onnx`` voice file). Synthesis pipes
    the text to piper's stdin; Piper writes WAV, converted with FFmpeg for
    non-WAV targets. Select it with ``provider.tts = piper_tts``; Windows
    SAPI stays the default when both are available.
    """

    def __init__(self, *, binary: str = "", voice_path: str = "") -> None:
        resolved_binary = binary or os.environ.get("ZERO_PIPER_BIN", "")
        resolved_voice = voice_path or os.environ.get("ZERO_PIPER_VOICE", "")
        super().__init__(
            id="piper_tts",
            label="Piper (offline neural TTS, opt-in)",
            kind="local",
            capabilities=(Capability.TTS,),
            model=resolved_voice,
            notes=("Uses a locally installed piper binary + voice model; "
                   "nothing is downloaded. Binary via ZERO_PIPER_BIN "
                   "(default: piper on PATH), voice via ZERO_PIPER_VOICE."),
        )
        self.binary = resolved_binary
        self.voice_path = resolved_voice
        self._status_cache: ProviderStatus | None = None

    def _resolve_binary(self) -> str:
        if self.binary:
            if Path(self.binary).is_file():
                return self.binary
            return shutil.which(self.binary) or ""
        return shutil.which("piper") or ""

    def status(self) -> ProviderStatus:
        if self._status_cache is not None:
            return self._status_cache
        exe = self._resolve_binary()
        if not exe:
            self._status_cache = ProviderStatus(
                False,
                "piper binary not found (install Piper locally or set ZERO_PIPER_BIN)",
                True)
        elif not self.voice_path:
            self._status_cache = ProviderStatus(
                False,
                "piper voice model not configured (set ZERO_PIPER_VOICE to a .onnx voice file)",
                True)
        elif not Path(self.voice_path).is_file():
            self._status_cache = ProviderStatus(
                False, f"piper voice model not found: {self.voice_path}", True)
        else:
            self._status_cache = ProviderStatus(
                True, f"piper ready ({exe} + {Path(self.voice_path).name})", True)
        return self._status_cache

    def synthesize_speech(self, text: str, out_path: Path) -> Path:
        if not (text or "").strip():
            raise ProviderUnavailable("no text supplied for speech synthesis")
        status = self.status()
        if not status.available:
            raise ProviderUnavailable(f"Piper TTS unavailable: {status.detail}")
        exe = self._resolve_binary()
        target = Path(out_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="zero-piper-") as tmp:
            wav_path = target if target.suffix.lower() == ".wav" else Path(tmp) / "speech.wav"
            cmd = [exe, "--model", self.voice_path, "--output_file", str(wav_path)]
            try:
                proc = subprocess.run(
                    cmd, input=text, capture_output=True, text=True, timeout=600)
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise ProviderUnavailable(f"Piper synthesis failed: {exc}") from exc
            if proc.returncode != 0 or not wav_path.is_file() or wav_path.stat().st_size == 0:
                tail = ((proc.stderr or "") + (proc.stdout or "")).strip().splitlines()
                detail = tail[-1] if tail else "no output produced"
                raise ProviderUnavailable(f"Piper synthesis failed: {detail}")
            if wav_path != target:
                WindowsSapiProvider._convert(wav_path, target)
        return target


def _hf_hub_cache() -> Path:
    override = os.environ.get("HF_HUB_CACHE") or os.environ.get("HF_HOME")
    if override:
        base = Path(override)
        return base if base.name == "hub" else base / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


class FasterWhisperProvider(Provider):
    """Offline speech-to-text via faster-whisper (already in the venv).

    Reports available only when the library is installed *and* the configured
    model is already in the Hugging Face cache, so the studio never triggers
    a surprise network download. Set ``ZERO_STT_ALLOW_DOWNLOAD=1`` to opt in
    to a first-use download explicitly. Model via ``ZERO_STT_MODEL``
    (default ``tiny.en``), language via ``ZERO_STT_LANGUAGE`` (default auto).
    """

    def __init__(self, *, model: str = "", language: str = "") -> None:
        resolved = model or os.environ.get("ZERO_STT_MODEL", "") or "tiny.en"
        super().__init__(
            id="faster_whisper",
            label="faster-whisper (offline STT)",
            kind="local",
            capabilities=(Capability.STT,),
            model=resolved,
            notes="Local CPU transcription. Model must be cached unless ZERO_STT_ALLOW_DOWNLOAD=1.",
        )
        self.language = language or os.environ.get("ZERO_STT_LANGUAGE", "")
        self._status_cache: ProviderStatus | None = None

    def _model_cached(self) -> bool:
        folder = _hf_hub_cache() / f"models--Systran--faster-whisper-{self.model}"
        snapshots = folder / "snapshots"
        return snapshots.is_dir() and any(snapshots.iterdir())

    def status(self) -> ProviderStatus:
        if self._status_cache is not None:
            return self._status_cache
        import importlib.util

        if importlib.util.find_spec("faster_whisper") is None:
            self._status_cache = ProviderStatus(False, "faster-whisper is not installed", True)
        elif self._model_cached():
            self._status_cache = ProviderStatus(True, f"model {self.model} cached locally", True)
        elif os.environ.get("ZERO_STT_ALLOW_DOWNLOAD") == "1":
            self._status_cache = ProviderStatus(
                True, f"model {self.model} will download on first use (ZERO_STT_ALLOW_DOWNLOAD=1)", True)
        else:
            self._status_cache = ProviderStatus(
                False,
                f"model {self.model} is not cached; first use would download it "
                "(set ZERO_STT_ALLOW_DOWNLOAD=1 or use a cached model)",
                True,
            )
        return self._status_cache

    def transcribe(self, audio_path: Path) -> dict[str, Any]:
        audio = Path(audio_path)
        if not audio.is_file():
            raise ProviderUnavailable(f"audio file not found: {audio}")
        status = self.status()
        if not status.available:
            raise ProviderUnavailable(f"faster-whisper STT unavailable: {status.detail}")
        try:
            from processing.subtitles import transcribe_with_whisper
        except Exception as exc:  # noqa: BLE001 - adapter boundary
            raise ProviderUnavailable(f"faster-whisper adapter unavailable: {exc}") from exc
        try:
            captions, detail = transcribe_with_whisper(
                audio, model_name=self.model, language=self.language)
        except Exception as exc:  # noqa: BLE001 - legacy engine raises its own error type
            raise ProviderUnavailable(f"transcription failed: {exc}") from exc
        segments = [
            {
                "start": round(float(c.start), 3),
                "end": round(float(c.end), 3),
                "text": c.text,
                "words": [
                    {"text": w.get("text", ""), "start": w.get("start"), "end": w.get("end")}
                    for w in (getattr(c, "words", None) or [])
                ],
            }
            for c in captions
        ]
        return {
            "text": " ".join(seg["text"] for seg in segments).strip(),
            "segments": segments,
            "captions": [[seg["start"], seg["end"], seg["text"]] for seg in segments],
            "language": detail.get("language", ""),
            "model": self.model,
            "provider": self.id,
            "detail": detail,
        }


class OfflineProvider(Provider):
    """The always-available, deterministic provider.

    It does **not** write prose or invent facts. It exists so the platform has a
    truthful answer when no language model is installed: structured, template
    driven planning only.
    """

    def __init__(self) -> None:
        super().__init__(
            id="offline",
            label="Offline planner (no language model)",
            kind="local",
            capabilities=(Capability.STRUCTURED,),
            model="zero-template-planner",
            notes="Deterministic structuring only. Does not invent facts or citations.",
        )

    def status(self) -> ProviderStatus:
        return ProviderStatus(True, "always available; template output only", True)
