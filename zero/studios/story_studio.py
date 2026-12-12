"""Story Studio — structure without invention.

When no language model is installed the studio returns a template outline with
explicit placeholders, not invented prose. When a model is available it is asked
for strict JSON and the result is validated before it is stored.
"""

from __future__ import annotations

import json
import wave
from pathlib import Path
from typing import Any

from ..core.media import ffmpeg_path
from ..errors import AgentError, ValidationError
from ..scripting import assemble, normalize_script, role_profile
from .base import Studio

TEMPLATE_BEATS = [
    {"name": "Hook", "intent": "state the promise of the piece in one line"},
    {"name": "Context", "intent": "give the viewer what they need to follow"},
    {"name": "Core", "intent": "deliver the main idea with evidence the user supplies"},
    {"name": "Turn", "intent": "show the consequence, contrast or demo"},
    {"name": "Close", "intent": "summarise and tell the viewer the next step"},
]


class StoryStudio(Studio):
    def __init__(self, projects: Any, providers: Any) -> None:
        super().__init__(
            id="story",
            title="Story Studio",
            description="Turns a request into a beat sheet, scene plan and narration slots.",
            capabilities=("outline", "beats", "scene_plan", "narration_tts", "voiceover", "scripted_narration"),
            tools=("template planner", "optional local language model", "Windows SAPI (offline TTS)"),
            notes="Never invents facts, statistics, quotes or citations.",
        )
        self.projects = projects
        self.providers = providers

    # ------------------------------------------------------------------ public
    def outline(
        self,
        project_id: str,
        request: str,
        *,
        kind: str = "short",
        scenes: int = 4,
        use_model: bool = True,
    ) -> dict[str, Any]:
        if not request or not request.strip():
            raise AgentError("a story request is required")
        scenes = max(1, min(12, int(scenes)))

        if use_model:
            model_result = self._model_outline(request, kind, scenes)
            if model_result is not None:
                self.projects.write_json(project_id, "story.json", model_result)
                return model_result

        story = {
            "title": request.strip().splitlines()[0][:70],
            "logline": request.strip(),
            "kind": kind,
            "provider": "offline-template",
            "beats": [dict(beat) for beat in TEMPLATE_BEATS],
            "scenes": [
                {
                    "index": index + 1,
                    "title": f"Scene {index + 1}",
                    "narration": "[add narration — no text is invented for you]",
                    "duration": 4.0,
                }
                for index in range(scenes)
            ],
            "claims": [],
            "sources": [],
            "note": (
                "Template outline only. Fill narration with your own verified content; "
                "ZERO does not invent facts, figures or citations."
            ),
        }
        self.projects.write_json(project_id, "story.json", story)
        return story

    def narrate(
        self,
        project_id: str,
        text: str,
        *,
        name: str = "narration",
        voice: str = "",
        rate: int | None = None,
    ) -> dict[str, Any]:
        """Synthesise ``text`` as narration audio inside the project.

        Uses the manager-selected TTS provider (Windows SAPI system voices
        offline). The words are the caller's — ZERO supplies the voice, and
        only installed system voices, never a cloned or imitated person's.
        Raises ``ProviderUnavailable`` when no TTS provider is available.
        """
        if not (text or "").strip():
            raise ValidationError("narration text is required")
        project_dir = Path(self.projects.get(project_id).root)
        out_dir = project_dir / "renders" / "voice"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{name}.wav"
        provider = self.providers.select("tts")
        result_path = self.providers.synthesize(text, out_path, voice=voice, rate=rate)
        duration = _wav_duration(result_path)
        return {
            "path": str(result_path),
            "provider": getattr(provider, "id", ""),
            "voice": (getattr(provider, "last_voice", "") or voice or getattr(provider, "voice", "")),
            "duration": duration,
            "chars": len(text),
            "text": text,
        }

    def narrate_with_captions(
        self,
        project_id: str,
        *,
        text: str = "",
        audio_path: str | Path = "",
        voice: str = "",
        rate: int | None = None,
        name: str = "narration",
    ) -> dict[str, Any]:
        """Produce narration audio plus heard captions with real timings.

        Either synthesises ``text`` (SAPI TTS) or adopts an existing
        ``audio_path``, then transcribes the result locally (faster-whisper)
        so captions carry the timings actually spoken. If transcription is
        unavailable the audio result still stands and ``transcription_error``
        records why — callers fall back to their own caption source instead
        of ZERO inventing timings. Raises ``ProviderUnavailable`` when TTS
        synthesis was requested but no TTS provider is available.
        """
        tts_provider = ""
        voice_used = voice
        if audio_path:
            audio = Path(audio_path)
            if not audio.is_file():
                raise ValidationError(f"narration audio not found: {audio}")
            duration = _wav_duration(audio)
        elif (text or "").strip():
            made = self.narrate(project_id, text, name=name, voice=voice, rate=rate)
            audio = Path(made["path"])
            duration = float(made["duration"] or 0.0)
            tts_provider = made.get("provider", "")
            voice_used = made.get("voice", voice_used)
        else:
            raise ValidationError("narration needs either text or an audio path")

        result: dict[str, Any] = {
            "audio": str(audio),
            "duration": duration,
            "supplied_text": text or "",
            "text": "",
            "captions": [],
            "segments": [],
            "tts_provider": tts_provider,
            "stt_provider": "",
            "model": "",
            "language": "",
            "voice": voice_used,
        }
        try:
            heard = self.providers.transcribe(audio)
        except Exception as exc:  # noqa: BLE001 - recorded, audio still usable
            result["transcription_error"] = str(exc)
            return result
        result.update({
            "text": heard.get("text", ""),
            "captions": heard.get("captions") or [],
            "segments": heard.get("segments") or [],
            "stt_provider": heard.get("provider", ""),
            "model": heard.get("model", ""),
            "language": heard.get("language", ""),
        })
        return result

    def build_script(self, project_id: str, script: dict[str, Any]) -> dict[str, Any]:
        """Validate a structured script and store it as ``script.json``."""
        normalized = normalize_script(script)
        self.projects.write_json(project_id, "script.json", normalized)
        return normalized

    def narrate_script(
        self,
        project_id: str,
        script: dict[str, Any],
        *,
        voice: str = "",
        rate: int | None = None,
        name: str = "narration",
    ) -> dict[str, Any]:
        """Narrate a structured script section by section and assemble it.

        Each section is synthesised with its role voice profile (rate offset,
        pause after, gain) and transcribed locally, so captions carry heard
        timings per section. Sections are joined with role gaps into one WAV.
        Sections without a transcript get proportional estimated captions,
        always flagged in ``warnings`` — never silently presented as heard.
        """
        normalized = self.build_script(project_id, script)
        sections = normalized["sections"]
        base_rate = 0 if rate is None else int(rate)

        results: list[dict[str, Any]] = []
        for index, section in enumerate(sections):
            profile = role_profile(section["role"])
            section_rate = max(-10, min(10, base_rate + int(round(profile["rate_offset"]))))
            results.append(self.narrate_with_captions(
                project_id,
                text=section["narration"],
                name=f"section_{index + 1:02d}_{section['role']}",
                voice=voice,
                rate=section_rate,
            ))

        assembled = assemble(sections, results)
        project_dir = Path(self.projects.get(project_id).root)
        out_path = project_dir / "renders" / "voice" / f"{name}.wav"
        _assemble_audio(
            [Path(r["audio"]) for r in results],
            assembled["gaps"],
            [role_profile(s["role"])["gain_db"] for s in sections],
            out_path,
        )

        enriched: list[dict[str, Any]] = []
        for section, result, boundary in zip(sections, results, assembled["boundaries"]):
            offset_captions = [
                [round(boundary["start"] + float(c[0]), 3),
                 round(boundary["start"] + float(c[1]), 3), str(c[2])]
                for c in (result.get("captions") or [])
            ]
            enriched.append({
                **section,
                "audio": result["audio"],
                "heard_text": result.get("text", ""),
                "start": boundary["start"],
                "end": boundary["end"],
                "captions": offset_captions,
            })

        heard_any = any(r.get("captions") for r in results)
        return {
            "audio": str(out_path),
            "duration": _wav_duration(out_path),
            "captions": assembled["captions"],
            "boundaries": assembled["boundaries"],
            "sections": enriched,
            "script": normalized,
            "warnings": list(normalized.get("warnings") or []) + assembled["warnings"],
            "text": " ".join((r.get("text") or "").strip() for r in results).strip(),
            "supplied_text": " ".join(s["narration"] for s in sections),
            "captions_timed_by": "heard" if heard_any else "estimated",
            "tts_provider": results[0].get("tts_provider", "") if results else "",
            "stt_provider": results[0].get("stt_provider", "") if results else "",
        }

    # ------------------------------------------------------------------ model
    def _model_outline(self, request: str, kind: str, scenes: int) -> dict[str, Any] | None:
        try:
            provider = self.providers.select("text")
        except Exception:  # noqa: BLE001 - unavailable provider is normal
            return None
        if getattr(provider, "id", "") == "offline":
            return None
        prompt = (
            "You are a video story planner. Return ONLY JSON with this shape: "
            '{"title": str, "logline": str, "beats": [{"name": str, "intent": str}], '
            f'"scenes": [{{"index": int, "title": str, "narration": str, "duration": float}}]}} '
            f"Use exactly {scenes} scenes. Base every factual statement strictly on the user "
            "request. If a fact is not in the request, use a bracketed placeholder instead of "
            f"inventing it. Request: {request}"
        )
        try:
            raw = provider.generate_text(prompt, system="Respond with JSON only.", max_tokens=900)
            data = json.loads(_strip_fence(raw))
        except Exception:  # noqa: BLE001 - malformed model output falls back to template
            return None
        if not isinstance(data, dict) or not isinstance(data.get("scenes"), list):
            return None
        cleaned_scenes = []
        for index, scene in enumerate(data["scenes"][:scenes]):
            if not isinstance(scene, dict):
                continue
            cleaned_scenes.append(
                {
                    "index": index + 1,
                    "title": str(scene.get("title") or f"Scene {index + 1}")[:90],
                    "narration": str(scene.get("narration") or "[add narration]"),
                    "duration": float(scene.get("duration") or 4.0),
                }
            )
        if not cleaned_scenes:
            return None
        return {
            "title": str(data.get("title") or request[:70]),
            "logline": str(data.get("logline") or request),
            "kind": kind,
            "provider": getattr(provider, "id", "model"),
            "beats": data.get("beats") if isinstance(data.get("beats"), list) else TEMPLATE_BEATS,
            "scenes": cleaned_scenes,
            "claims": [],
            "sources": [],
            "note": (
                "Generated by a local model. Review every statement before publishing; "
                "ZERO does not verify model output."
            ),
        }


def _assemble_audio(paths: list[Path], gaps: list[float], gains_db: list[float], out_path: Path) -> Path:
    """Join section WAVs with silence gaps and per-section gain (FFmpeg)."""
    import shutil
    import subprocess

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if len(paths) == 1:
        shutil.copyfile(paths[0], out_path)
        return out_path
    cmd = [ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error"]
    for path in paths:
        cmd += ["-i", str(path)]
    cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=mono:sample_rate=48000"]
    silence_index = len(paths)

    parts: list[str] = []
    labels: list[str] = []
    if gaps:
        split_labels = "".join(f"[gs{i}]" for i in range(len(gaps)))
        parts.append(f"[{silence_index}:a]asplit={len(gaps)}{split_labels}")
    for index, gain_db in enumerate(gains_db):
        linear = 10 ** (float(gain_db) / 20.0)
        parts.append(f"[{index}:a]aresample=48000,volume={linear:.3f}[s{index}]")
        labels.append(f"[s{index}]")
        if index < len(gaps):
            parts.append(f"[gs{index}]atrim=0:{float(gaps[index]):.3f},asetpts=PTS-STARTPTS[g{index}]")
            labels.append(f"[g{index}]")
    chain = "".join(labels)
    parts.append(f"{chain}concat=n={len(labels)}:v=0:a=1[aout]")
    cmd += ["-filter_complex", ";".join(parts), "-map", "[aout]",
            "-c:a", "pcm_s16le", str(out_path)]
    subprocess.run(cmd, check=True, timeout=300)
    return out_path


def _wav_duration(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as handle:
            frames = handle.getnframes()
            rate_hz = handle.getframerate() or 1
            return round(frames / rate_hz, 3) if frames else 0.0
    except (wave.Error, OSError):
        return 0.0


def _strip_fence(text: str) -> str:
    stripped = (text or "").strip()
    if stripped.startswith("```"):
        stripped = stripped.split("\n", 1)[-1]
        if stripped.endswith("```"):
            stripped = stripped[:-3]
    return stripped.strip()
