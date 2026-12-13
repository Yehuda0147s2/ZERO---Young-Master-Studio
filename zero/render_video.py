"""The platform's vertical video renderer.

This does not reimplement the vintage pipeline's tricks blindly: it reuses the
proven title-card and ASS caption builders from ``processing`` and wraps them in
a focused filter graph (cover-scale, crop, title overlay, burnt captions,
optional music bed, H.264/AAC). Every render is probed afterwards.
"""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from processing.config import Config
from processing.editor import render_title_png
from processing.subtitles import Caption, to_ass, write_srt

from .core.media import extract_poster, ffmpeg_path, poster_timestamp, probe

CROP_MODES = {"center", "left", "right", "position"}
X264_PRESETS = {"ultrafast", "superfast", "veryfast", "faster", "fast",
                "medium", "slow", "slower", "veryslow", "placebo"}


@dataclass
class ShortSpec:
    """Everything needed to render one vertical clip."""

    title: str = ""
    category: str = "STUDIO"
    start: float = 0.0
    duration: float = 12.0
    width: int = 1080
    height: int = 1920
    fps: int = 30
    # Deliverable-grade first encode (upgraded from CRF 20): visibly cleaner
    # captions, gradients and character edges, especially after the
    # compositor's second encode. Preset stays ``medium`` — at a fixed CRF,
    # ``slow`` mainly shrinks files at several times the encode cost (a full
    # 1080x1920 tutorial encode dominated the test suite at ``slow``).
    # Draft/test renders pass ultrafast explicitly.
    crf: int = 18
    preset: str = "medium"
    crop: str = "center"
    position: float = 0.5
    captions: list[tuple[float, float, str]] = field(default_factory=list)
    music: str = ""
    music_gain: float = 0.28
    voiceover: str = ""
    voiceover_gain: float = 1.0
    titles_enabled: bool = True
    # Timed section cards: [{"png": path, "start": float, "end": float, ...}]
    overlays: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "category": self.category,
            "start": self.start,
            "duration": self.duration,
            "width": self.width,
            "height": self.height,
            "fps": self.fps,
            "crf": self.crf,
            "preset": self.preset,
            "crop": self.crop,
            "position": self.position,
            "captions": [list(c) for c in self.captions],
            "music": self.music,
            "voiceover": self.voiceover,
            "titles_enabled": self.titles_enabled,
            "overlays": [dict(o) for o in self.overlays],
        }


def _crop_offset(scaled: int, target: int, mode: str, position: float) -> int:
    extra = max(0, scaled - target)
    if mode == "left":
        return 0
    if mode == "right":
        return extra
    if mode == "position":
        return int(round(extra * max(0.0, min(1.0, position))))
    return extra // 2


def build_filters(
    info: dict[str, Any],
    spec: ShortSpec,
    *,
    title_png: Path | None,
    ass_name: str | None,
    source_audio: bool,
    music: Path | None,
    voiceover: Path | None = None,
    overlays: list[tuple[Path, float, float]] | None = None,
) -> tuple[str, list[str], dict[str, int]]:
    """Return ``(filter_complex, extra_inputs, input_indices)``."""
    sw, sh = int(info["width"]), int(info["height"])
    w, h = spec.width, spec.height
    scale = max(w / sw, h / sh)
    scaled_w, scaled_h = round(sw * scale), round(sh * scale)
    x = _crop_offset(scaled_w, w, spec.crop, spec.position)
    y = _crop_offset(scaled_h, h, spec.crop, spec.position)

    parts = [
        f"[0:v]scale={scaled_w}:{scaled_h}:flags=lanczos,"
        f"crop={w}:{h}:{x}:{y},setsar=1,fps={spec.fps}[base]"
    ]
    current = "base"
    extra_inputs: list[str] = []
    next_index = 1  # input 0 is the source video; extra inputs follow

    if title_png is not None:
        extra_inputs += ["-i", str(title_png)]
        index = next_index
        next_index += 1
        parts.append(f"[{current}][{index}:v]overlay=0:0:format=auto[withtitle]")
        current = "withtitle"

    # Timed section cards sit above the title but below the captions, so
    # burnt subtitles always stay readable on top of a card.
    for position, (card_path, card_start, card_end) in enumerate(overlays or []):
        extra_inputs += ["-loop", "1", "-framerate", str(spec.fps), "-i", str(card_path)]
        index = next_index
        next_index += 1
        label = f"card{position}"
        parts.append(
            f"[{current}][{index}:v]overlay=0:0:format=auto:"
            f"enable='between(t,{float(card_start):.3f},{float(card_end):.3f})'[{label}]"
        )
        current = label

    if ass_name:
        parts.append(f"[{current}]ass={ass_name}[withsubs]")
        current = "withsubs"

    audio_map: list[str] = []
    if voiceover is not None:
        # External narration replaces the source audio entirely. It is padded
        # with silence / trimmed to the clip duration so the export length is
        # governed by the video, never by a short or long narration file.
        extra_inputs += ["-i", str(voiceover)]
        voice_index = next_index
        next_index += 1
        voice_chain = (
            f"[{voice_index}:a]aresample=48000,volume={spec.voiceover_gain:.3f},"
            f"apad,atrim=0:{spec.duration:.3f}[voice]"
        )
        if music is not None:
            extra_inputs += ["-i", str(music)]
            music_index = next_index
            next_index += 1
            parts.append(
                voice_chain
                + f";[{music_index}:a]volume={spec.music_gain}[bed];"
                "[voice][bed]amix=inputs=2:duration=first:dropout_transition=0,"
                "loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
            )
        else:
            parts.append(voice_chain + ";[voice]loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
        audio_map = ["-map", "[aout]"]
    elif music is not None:
        extra_inputs += ["-i", str(music)]
        music_index = next_index
        next_index += 1
        if source_audio:
            parts.append(
                f"[0:a]volume=0.85[voice];[{music_index}:a]volume={spec.music_gain}[bed];"
                "[voice][bed]amix=inputs=2:duration=first:dropout_transition=0,"
                "loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
            )
        else:
            parts.append(
                f"[{music_index}:a]volume={max(1.0, spec.music_gain)}[bed];"
                "[bed]loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
            )
        audio_map = ["-map", "[aout]"]
    elif source_audio:
        audio_map = ["-map", "0:a:0", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    else:
        audio_map = ["-an"]

    parts.append(f"[{current}]format=yuv420p[vout]")
    return ";".join(parts), extra_inputs, {"video": 0, "audio": 1}


def render_short(source: Path | str, out_path: Path | str, spec: ShortSpec) -> dict[str, Any]:
    """Render one vertical short and return a report with the probed result."""
    src = Path(source)
    if not src.is_file():
        raise FileNotFoundError(f"source clip not found: {src}")
    if spec.duration <= 0:
        raise ValueError("duration must be greater than zero")
    if spec.crop not in CROP_MODES:
        raise ValueError(f"crop must be one of {sorted(CROP_MODES)}")
    if isinstance(spec.crf, bool) or not isinstance(spec.crf, int) or not (0 <= spec.crf <= 51):
        raise ValueError("crf must be an integer between 0 and 51")
    if spec.preset not in X264_PRESETS:
        raise ValueError(f"preset must be one of {sorted(X264_PRESETS)}")
    if isinstance(spec.fps, bool) or not isinstance(spec.fps, int) or not (1 <= spec.fps <= 120):
        raise ValueError("fps must be an integer between 1 and 120")
    if (spec.width <= 0 or spec.height <= 0
            or spec.width % 2 or spec.height % 2):
        raise ValueError("width/height must be positive even integers (yuv420p)")
    info = probe(src)
    if not info["ok"] or not info["has_video"]:
        raise ValueError(f"source is not a readable video: {src}")

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    music = Path(spec.music) if spec.music else None
    if music and not music.is_file():
        raise FileNotFoundError(f"music bed not found: {music}")
    voiceover = Path(spec.voiceover) if spec.voiceover else None
    if voiceover and not voiceover.is_file():
        raise FileNotFoundError(f"voiceover audio not found: {voiceover}")
    if voiceover:
        voice_info = probe(voiceover)
        if not voice_info["ok"] or not voice_info["has_audio"]:
            raise ValueError(f"voiceover is not readable audio: {voiceover}")
    overlay_inputs: list[tuple[Path, float, float]] = []
    for overlay in spec.overlays:
        card = Path(str(overlay.get("png") or ""))
        if not card.is_file():
            raise FileNotFoundError(f"overlay card not found: {card}")
        o_start = max(0.0, float(overlay.get("start") or 0.0))
        o_end = min(float(spec.duration), float(overlay.get("end") or 0.0))
        if o_end <= o_start:
            continue
        overlay_inputs.append((card, o_start, o_end))

    captions_for_sidecar: list[Caption] = []
    with tempfile.TemporaryDirectory(prefix="zero-render-") as tmp:
        work = Path(tmp)
        config = Config.from_defaults(work, {"titles": {"font_size": 112, "color": "#FFFFFF"}})
        font = Path("C:/Windows/Fonts/impact.ttf")
        title_png = None
        if spec.titles_enabled and spec.title.strip():
            title_png = render_title_png(
                spec.title,
                spec.category,
                width=spec.width,
                height=spec.height,
                config=config,
                font_path=font if font.is_file() else None,
                cache_dir=work / "titles",
            )
        ass_name = None
        if spec.captions:
            captions = [
                Caption(start=float(a), end=float(b), text=str(text))
                for a, b, text in spec.captions
                if float(b) > float(a) and str(text).strip()
            ]
            if captions:
                captions_for_sidecar = list(captions)
                write_srt(work / "captions.srt", captions)
                (work / "captions.ass").write_text(
                    to_ass(
                        captions,
                        width=spec.width,
                        height=spec.height,
                        font="Impact",
                        font_size=58,
                        margin_v=240,
                    ),
                    encoding="utf-8",
                )
                ass_name = "captions.ass"

        filters, extra_inputs, _ = build_filters(
            info,
            spec,
            title_png=title_png,
            ass_name=ass_name,
            source_audio=bool(info["has_audio"]),
            music=music,
            voiceover=voiceover,
            overlays=overlay_inputs,
        )
        cmd = [
            ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{max(0.0, spec.start):.3f}",
            "-t", f"{spec.duration:.3f}",
            "-i", str(src),
            *extra_inputs,
            "-filter_complex", filters,
            "-map", "[vout]",
        ]
        if voiceover is not None or music is not None or not info["has_audio"]:
            if voiceover is not None or music is not None:
                cmd += ["-map", "[aout]"]
            else:
                cmd += ["-an"]
        else:
            cmd += ["-map", "0:a:0"]
        cmd += [
            "-c:v", "libx264", "-preset", spec.preset, "-crf", str(spec.crf),
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-r", str(spec.fps), "-shortest",
            str(target),
        ]
        if music is None and voiceover is None and not info["has_audio"]:
            cmd = [c for c in cmd if c not in {"-c:a", "aac", "-b:a", "192k", "-ar", "48000"}]
        proc = subprocess.run(cmd, capture_output=True, text=True, cwd=work, timeout=3600)
        if proc.returncode != 0:
            tail = (proc.stderr or "ffmpeg failed").strip().splitlines()[-1]
            raise RuntimeError(f"render failed: {tail}")

    # Persist a sidecar SRT next to the exported video so captions travel with
    # the file even when they are also burnt in.
    sidecar_path: str | None = None
    if captions_for_sidecar:
        try:
            sidecar = target.with_suffix(".srt")
            write_srt(sidecar, captions_for_sidecar)
            sidecar_path = str(sidecar)
        except OSError:
            sidecar_path = None

    result = probe(target)
    expected = spec.duration
    tolerance = max(0.35, expected * 0.06)
    # Poster frame beside the export (best-effort: never fails a good render).
    poster_path: str | None = None
    try:
        poster = extract_poster(
            target, target.with_name(target.stem + ".poster.png"),
            timestamp=poster_timestamp(float(result["duration"])))
        poster_path = str(poster)
    except Exception:  # noqa: BLE001 - poster is decoration, video is the deliverable
        poster_path = None
    return {
        "output": str(target),
        "spec": spec.to_dict(),
        "media": result,
        "poster_frame": poster_path,
        "duration_ok": abs(result["duration"] - expected) <= tolerance,
        "resolution_ok": (result["width"], result["height"]) == (spec.width, spec.height),
        "expected_duration": round(expected, 3),
        "rendered_duration": round(result["duration"], 3),
        "sidecar_srt": sidecar_path,
        "captions_count": len(captions_for_sidecar),
    }


def concat_shorts(paths: Iterable[Path | str], out_path: Path | str) -> dict[str, Any]:
    """Join identically encoded shorts with the concat demuxer."""
    files = [Path(p) for p in paths]
    if not files:
        raise ValueError("no clips to concatenate")
    for file in files:
        if not file.is_file():
            raise FileNotFoundError(f"missing clip: {file}")
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="zero-concat-") as tmp:
        listing = Path(tmp) / "inputs.txt"
        listing.write_text(
            "".join(f"file '{file.as_posix()}'\n" for file in files), encoding="utf-8"
        )
        cmd = [
            ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(listing),
            "-c", "copy", "-movflags", "+faststart", str(target),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if proc.returncode != 0:
            tail = (proc.stderr or "concat failed").strip().splitlines()[-1]
            raise RuntimeError(f"concatenation failed: {tail}")
    return {"output": str(target), "clips": len(files), "media": probe(target)}
