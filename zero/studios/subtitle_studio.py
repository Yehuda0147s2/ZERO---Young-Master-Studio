"""Subtitle Studio — SRT and ASS output using the proven caption builders."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from processing.fonts import resolve_font, subtitle_font_family
from processing.subtitles import Caption, to_ass, to_srt, write_ass, write_srt

from ..core.media import ffmpeg_path
from ..errors import ProviderUnavailable, ValidationError
from .base import Studio


def _captions(entries: list[dict[str, Any]] | list[tuple[Any, ...]]) -> list[Caption]:
    captions: list[Caption] = []
    for entry in entries:
        if isinstance(entry, dict):
            start, end, text = entry.get("start"), entry.get("end"), entry.get("text")
        else:
            start, end, text = (list(entry) + [None, None, None])[:3]
        try:
            start_f, end_f = float(start), float(end)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"invalid caption timing: {entry!r}") from exc
        if end_f <= start_f:
            continue
        captions.append(Caption(start=start_f, end=end_f, text=str(text or "").strip()))
    return [c for c in captions if c.text]


class SubtitleStudio(Studio):
    def __init__(self, projects: Any, providers: Any = None) -> None:
        super().__init__(
            id="subtitle",
            title="Subtitle Studio",
            description="Writes SRT and styled ASS captions for vertical video.",
            capabilities=("srt", "ass", "style", "transcribe"),
            tools=("processing.subtitles", "system fonts", "faster-whisper (offline STT)"),
            notes="Captions are authored data, or transcribed locally on explicit request; audio is never sent anywhere.",
        )
        self.projects = projects
        self.providers = providers

    def write(
        self,
        project_id: str,
        entries: list[dict[str, Any]] | list[tuple[Any, ...]],
        *,
        name: str = "captions",
        width: int = 1080,
        height: int = 1920,
        font_size: int = 58,
    ) -> dict[str, Any]:
        captions = _captions(entries)
        if not captions:
            raise ValidationError("no valid captions were supplied")
        project_dir = Path(self.projects.get(project_id).root)
        out_dir = project_dir / "renders" / "subtitles"
        out_dir.mkdir(parents=True, exist_ok=True)
        srt_path = write_srt(out_dir / f"{name}.srt", captions)

        try:
            font_choice = resolve_font(None)
            family = subtitle_font_family(font_choice)
        except Exception:  # noqa: BLE001 - font discovery is best effort
            family = "Impact"
        ass_path = write_ass(
            out_dir / f"{name}.ass",
            captions,
            width=width,
            height=height,
            font=family,
            font_size=font_size,
        )
        return {
            "srt": str(srt_path),
            "ass": str(ass_path),
            "count": len(captions),
            "preview": to_srt(captions).splitlines()[:8],
            "style_preview": to_ass(captions, width=width, height=height, font=family).splitlines()[0],
            "font": family,
        }

    def sidecar(
        self,
        video_path: Path | str,
        entries: list[dict[str, Any]] | list[tuple[Any, ...]],
    ) -> dict[str, Any]:
        """Write a persisted sidecar ``<video-stem>.srt`` next to the video.

        Returns ``{"srt": ..., "count": ...}``. The SRT is written alongside the
        exported MP4 so the captions travel with the file even when no
        subtitle track is embedded.
        """
        video = Path(video_path)
        captions = _captions(entries)
        if not captions:
            raise ValidationError("no valid captions were supplied for the sidecar")
        video.parent.mkdir(parents=True, exist_ok=True)
        srt_path = video.with_suffix(".srt")
        write_srt(srt_path, captions)
        return {"video": str(video), "srt": str(srt_path), "count": len(captions)}

    def bake_soft_subs(
        self,
        video_path: Path | str,
        srt_path: Path | str,
        *,
        out_path: Path | str | None = None,
    ) -> dict[str, Any]:
        """Embed a soft (mov_text) subtitle track into a copy of the video.

        The original file is left untouched unless ``out_path`` is the same.
        Returns a dict with the output path and the subtitle metadata.
        """
        video = Path(video_path)
        srt = Path(srt_path)
        if not video.is_file():
            raise ValidationError(f"video not found: {video}")
        if not srt.is_file():
            raise ValidationError(f"subtitle file not found: {srt}")
        target = Path(out_path) if out_path else video.with_name(video.stem + "_subs" + video.suffix)
        target.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(video),
            "-i", str(srt),
            "-map", "0:v:0", "-map", "0:a?", "-map", "1:0",
            "-c:v", "copy", "-c:a", "copy", "-c:s", "mov_text",
            "-metadata:s:s:0", "language=und",
            "-metadata:s:s:0", "title=ZERO Captions",
            str(target),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if proc.returncode != 0:
            tail = (proc.stderr or "ffmpeg subtitle embed failed").strip().splitlines()[-1]
            raise ValidationError(f"failed to embed subtitles: {tail}")
        return {"video": str(video), "srt": str(srt), "output": str(target), "track": "mov_text"}

    def transcribe(
        self,
        project_id: str,
        audio_path: Path | str,
        *,
        name: str = "transcript",
        width: int = 1080,
        height: int = 1920,
    ) -> dict[str, Any]:
        """Transcribe project audio locally and write SRT/ASS captions for it.

        Uses whichever STT provider the manager selects (faster-whisper
        offline on this machine). Raises :class:`ProviderUnavailable` when no
        speech provider is available — ZERO never fabricates a transcript.
        """
        if self.providers is None:
            raise ProviderUnavailable("Subtitle Studio was wired without a provider manager")
        audio = Path(audio_path)
        if not audio.is_file():
            raise ValidationError(f"audio not found: {audio}")
        result = self.providers.transcribe(audio)
        entries = result.get("captions") or []
        if not entries:
            raise ValidationError(
                "no speech segments were found in the audio; refusing to fabricate captions")
        written = self.write(
            project_id, entries, name=name, width=width, height=height)
        return {
            **written,
            "audio": str(audio),
            "text": result.get("text", ""),
            "provider": result.get("provider", ""),
            "model": result.get("model", ""),
            "language": result.get("language", ""),
        }
