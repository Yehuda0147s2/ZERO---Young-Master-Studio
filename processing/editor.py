"""Per-clip edit: crop, zoom, title card, captions, audio mix, H.264/AAC encode."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .audio import build_audio_plan, extract_audio_args
from .config import Clip, Config
from .cropper import CropPlan, plan_crop
from .downloader import SourceResult
from .effects import fade_filters, frames_for, title_fade_filters, zoompan_filter
from .environment import Binaries
from .fonts import font_family_name, resolve_font, subtitle_font_family
from .subtitles import (
    Caption,
    captions_from_clip,
    split_caption,
    transcribe_with_whisper,
    whisper_available,
    write_ass,
)
from .utils import (
    CommandError,
    ZeroError,
    atomic_replace,
    clamp,
    ensure_dir,
    human_bytes,
    media_info,
    read_json,
    run,
    run_with_progress,
    short_hash,
    write_json,
)

LOG = logging.getLogger("zero")


@dataclass
class EditedResult:
    clip: Clip
    path: Path
    media: dict[str, Any]
    crop: CropPlan
    captions_source: str = "none"
    reused: bool = False
    duration: float = 0.0
    warnings: list[str] = field(default_factory=list)


def video_encoder_args(config: Config) -> list[str]:
    """Encoder arguments for the configured H.264 encoder."""
    codec = str(config.get("video.codec", "libx264") or "libx264").lower()
    preset = str(config.get("video.preset", "medium") or "medium")
    crf = int(config.get("video.crf", 20) or 20)
    if codec == "libx264":
        return ["-c:v", "libx264", "-preset", preset, "-crf", str(crf)]
    if codec == "h264_nvenc":
        nvenc_preset = {"ultrafast": "p1", "superfast": "p2", "veryfast": "p3",
                        "faster": "p4", "fast": "p5", "medium": "p6", "slow": "p7"}.get(preset, "p5")
        return ["-c:v", "h264_nvenc", "-preset", nvenc_preset, "-cq", str(crf), "-b:v", "0"]
    if codec == "h264_qsv":
        qsv_preset = preset if preset in {"veryfast", "faster", "fast", "medium", "slow", "slower"} else "medium"
        return ["-c:v", "h264_qsv", "-preset", qsv_preset, "-global_quality", str(crf)]
    if codec == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "balanced", "-qp_i", str(crf), "-qp_p", str(crf)]
    raise ZeroError(f"unsupported video codec {codec!r}; use libx264, h264_nvenc, h264_qsv or h264_amf")


def _load_font(path: Path | None, size: int):
    from PIL import ImageFont

    if path is not None:
        try:
            return ImageFont.truetype(str(path), size)
        except OSError:
            LOG.warning("could not load font %s; using Pillow default", path)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - Pillow < 10
        return ImageFont.load_default()


def _wrap_text(draw: Any, text: str, font: Any, max_width: float) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if draw.textlength(candidate, font=font) <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def render_title_png(
    title: str,
    category: str,
    *,
    width: int,
    height: int,
    config: Config,
    font_path: Path | None,
    cache_dir: Path,
) -> Path | None:
    """Render an RGBA title card with auto-fit typography and a GTA-inspired chip."""
    if not bool(config.get("titles.enabled", True)) or not title.strip():
        return None
    from PIL import Image, ImageDraw

    scale = height / 1920.0
    start_size = max(18, int(int(config.get("titles.font_size", 112)) * scale))
    min_size = max(12, int(int(config.get("titles.min_font_size", 56)) * scale))
    max_width = float(config.get("titles.max_width", 900)) * scale
    margin_side = int(config.get("titles.margin_side", 90) * scale)
    margin_top = int(config.get("titles.margin_top", 220) * scale)
    stroke_width = max(1, int(config.get("titles.stroke_width", 8) * scale))
    shadow_dx, shadow_dy = [int(v * scale) for v in (config.get("titles.shadow_offset", [6, 8]) or [6, 8])]
    color = str(config.get("titles.color", "#FFFFFF"))
    stroke = str(config.get("titles.stroke", "#000000"))
    shadow = str(config.get("titles.shadow", "#000000"))
    accent = str(config.get("titles.accent", "#F5C518"))
    chip_text_color = str(config.get("titles.chip_text", "#101010"))
    line_spacing = float(config.get("titles.line_spacing", 1.08) or 1.08)
    max_lines = 4

    key = short_hash(json.dumps({
        "title": title, "category": category, "size": [width, height],
        "font": str(font_path), "font_mtime": font_path.stat().st_mtime if font_path and font_path.exists() else 0,
        "titles": config.get("titles"), "version": __version__,
    }, sort_keys=True, default=str))
    target = ensure_dir(cache_dir) / f"title_{key}.png"
    if target.is_file() and target.stat().st_size > 0:
        return target

    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    font = _load_font(font_path, start_size)
    lines = _wrap_text(draw, title.strip(), font, max_width)
    size = start_size
    while (len(lines) > max_lines or any(draw.textlength(line, font=font) > max_width for line in lines)) and size > min_size:
        size = max(min_size, size - 4)
        font = _load_font(font_path, size)
        lines = _wrap_text(draw, title.strip(), font, max_width)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(" .,;:") + "…"

    chip_font = _load_font(font_path, max(12, int(size * 0.36)))
    chip_label = (category or "GAMING").upper()[:22]
    chip_pad_x = max(8, int(22 * scale))
    chip_pad_y = max(4, int(12 * scale))
    chip_bbox = draw.textbbox((0, 0), chip_label, font=chip_font)
    chip_w = chip_bbox[2] - chip_bbox[0] + chip_pad_x * 2
    chip_h = chip_bbox[3] - chip_bbox[1] + chip_pad_y * 2
    chip_x, chip_y = margin_side, margin_top
    draw.rounded_rectangle(
        [chip_x, chip_y, chip_x + chip_w, chip_y + chip_h],
        radius=max(4, int(12 * scale)), fill=accent,
    )
    draw.text(
        (chip_x + chip_pad_x, chip_y + chip_pad_y - chip_bbox[1]),
        chip_label, font=chip_font, fill=chip_text_color,
    )

    line_height = int(size * line_spacing)
    text_y = chip_y + chip_h + int(34 * scale)
    for line in lines:
        draw.text((margin_side + shadow_dx, text_y + shadow_dy), line, font=font,
                  fill=(*_rgb(shadow), 200), stroke_width=stroke_width, stroke_fill=(*_rgb(shadow), 200))
        draw.text((margin_side, text_y), line, font=font, fill=color,
                  stroke_width=stroke_width, stroke_fill=stroke)
        text_y += line_height

    rule_y = text_y + int(20 * scale)
    draw.rounded_rectangle(
        [margin_side, rule_y, margin_side + int(190 * scale), rule_y + max(3, int(8 * scale))],
        radius=max(2, int(4 * scale)), fill=accent,
    )
    image.save(target, "PNG")
    LOG.debug("title card rendered: %s", target.name)
    return target


def _rgb(value: str) -> tuple[int, int, int]:
    text = value.strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    try:
        return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except (ValueError, IndexError):
        return 255, 255, 255


class Editor:
    def __init__(
        self,
        config: Config,
        binaries: Binaries,
        *,
        force: bool = False,
        progress: Callable[[str, float], None] | None = None,
    ) -> None:
        self.config = config
        self.binaries = binaries
        self.force = force
        self.progress = progress
        self.work_root = ensure_dir(config.path("paths.work"))
        self.shorts_dir = ensure_dir(config.path("paths.output_shorts"))
        self.metadata_dir = ensure_dir(config.path("paths.output_metadata"))
        self.font = resolve_font(config)
        if not self.font.ok:
            LOG.warning(self.font.detail)

    # ------------------------------------------------------------------ public
    def render_all(self, sources: list[SourceResult]) -> tuple[list[EditedResult], list[dict[str, Any]]]:
        results: list[EditedResult] = []
        failures: list[dict[str, Any]] = []
        for position, source in enumerate(sources, start=1):
            try:
                if self.progress:
                    self.progress(f"Editing {source.clip.name}", (position - 1) / len(sources) * 100)
                results.append(self.render(source))
                if self.progress:
                    self.progress(f"Edited {source.clip.name}", position / len(sources) * 100)
            except Exception as exc:  # noqa: BLE001 - collect and report all failures
                LOG.error("clip %s failed during edit: %s", source.clip.name, exc)
                failures.append({
                    "clip": source.clip.name, "index": source.clip.index,
                    "stage": "edit", "error": str(exc),
                })
        return results, failures

    def render(self, source: SourceResult) -> EditedResult:
        clip = source.clip
        duration = round(float(source.requested_duration), 3)
        if duration <= 0:
            raise ZeroError(f"{clip.name}: zero-length segment")
        work = ensure_dir(self.work_root / clip.clip_id)
        output = self.shorts_dir / clip.output_name
        sidecar = self.metadata_dir / f"{output.stem}_edit.json"

        source_media = media_info(self.binaries.ffprobe, source.path)  # type: ignore[arg-type]
        if not source_media["has_video"]:
            raise ZeroError(f"{clip.name}: source has no video stream")
        crop = plan_crop(source_media, self.config, source_path=source.path)
        music = self._music_path(clip)
        title_png = render_title_png(
            clip.title, clip.category, width=self.config.width, height=self.config.height,
            config=self.config, font_path=self.font.path, cache_dir=self.work_root / "titles",
        )
        captions, captions_source, caption_warnings = self._captions(clip, source, work, duration)
        render_hash = self._render_hash(clip, source, duration, crop, captions_source, music, title_png)

        if not self.force and output.is_file():
            previous = read_json(sidecar, {}) or {}
            if previous.get("render_hash") == render_hash:
                try:
                    media = media_info(self.binaries.ffprobe, output)  # type: ignore[arg-type]
                    if self._output_ok(media, duration):
                        LOG.info("reusing rendered short %s (hash match)", output.name)
                        return EditedResult(clip, output, media, crop, captions_source,
                                            reused=True, duration=duration,
                                            warnings=[*crop.warnings, *caption_warnings])
                except Exception as exc:  # noqa: BLE001 - stale output is re-rendered
                    LOG.warning("existing short is unreadable (%s); re-rendering", exc)
            else:
                LOG.info("render inputs changed; re-rendering %s", output.name)

        ass_name = "subs.ass"
        ass_path = work / ass_name
        has_subs = bool(captions) and bool(self.config.get("subtitles.enabled", True))
        if has_subs:
            width = self.config.width
            height = self.config.height
            scale = width / 1080.0
            write_ass(
                ass_path, captions,
                width=width, height=height,
                font=subtitle_font_family(self.config),
                font_size=max(12, int(int(self.config.get("subtitles.font_size", 56)) * scale)),
                margin_v=max(20, int(int(self.config.get("subtitles.margin_v", 260)) * height / 1920)),
                primary="#FFFFFF",
                secondary=str(self.config.get("titles.accent", "#F5C518")),
                outline="#000000",
                highlight_words=bool(self.config.get("subtitles.highlight_words", True)),
            )

        temp = work / "out.tmp.mp4"
        args = self._compose_args(
            source=source, duration=duration, crop=crop, music=music,
            title_png=title_png, ass_name=ass_name, with_subtitles=has_subs,
            output=temp, clip=clip,
        )
        LOG.info("rendering %s (%.2fs, %s)", clip.name, duration, crop.detail)
        try:
            self._run(args, duration, cwd=work)
        except CommandError as exc:
            message = str(exc).lower()
            if has_subs and ("subtitles" in message or "libass" in message or "font" in message):
                LOG.warning("subtitle burn failed (%s); retrying without burned captions", exc)
                captions_source += " (burn failed)"
                caption_warnings.append("subtitle burn failed; exported without burned captions")
                has_subs = False
                args = self._compose_args(
                    source=source, duration=duration, crop=crop, music=music,
                    title_png=title_png, ass_name=ass_name, with_subtitles=False,
                    output=temp, clip=clip,
                )
                self._run(args, duration, cwd=work)
            else:
                raise

        media = media_info(self.binaries.ffprobe, temp)  # type: ignore[arg-type]
        if not self._output_ok(media, duration):
            raise ZeroError(
                f"{clip.name}: rendered output failed verification "
                f"({media['width']}x{media['height']}, {media['duration']:.2f}s, "
                f"audio={media['has_audio']}); expected {self.config.width}x{self.config.height}, "
                f"{duration:.2f}s"
            )
        final = atomic_replace(temp, output)
        write_json(sidecar, {
            "clip": {"name": clip.name, "index": clip.index, "title": clip.title,
                     "category": clip.category, "start": clip.start, "end": clip.end},
            "source": {"path": str(source.path), "origin": source.origin,
                       "cache": source.from_cache, "media": source_media},
            "crop": {
                "mode": crop.mode, "position": round(crop.position, 4),
                "source": list(crop.source), "scaled": list(crop.scaled),
                "offset": list(crop.offset), "detail": crop.detail,
            },
            "captions": {"source": captions_source, "events": len(captions),
                         "burned": has_subs},
            "audio": {"music": str(music) if music else None,
                      "source_audio": bool(source_media["has_audio"])},
            "encoding": {"codec": self.config.get("video.codec"), "crf": self.config.get("video.crf"),
                         "fps": self.config.fps, "size": [self.config.width, self.config.height]},
            "media": media,
            "warnings": [*crop.warnings, *caption_warnings],
            "render_hash": render_hash,
            "output": str(final),
            "created_by": f"ZERO {__version__}",
        })
        LOG.info("rendered %s (%s)", final.name, human_bytes(final.stat().st_size))
        return EditedResult(
            clip, final, media, crop, captions_source, reused=False,
            duration=duration, warnings=[*crop.warnings, *caption_warnings],
        )

    # ----------------------------------------------------------------- helpers
    def _run(self, args: list[str], duration: float, *, cwd: Path) -> None:
        if self.progress:
            self.progress("Rendering", 0.0)
        run_with_progress(
            args, duration=duration,
            on_progress=(lambda pct: self.progress("Rendering", pct)) if self.progress else None,
            timeout=3600,
            cwd=cwd,
        )

    def _output_ok(self, media: dict[str, Any], duration: float) -> bool:
        return (
            media.get("has_video", False)
            and media.get("has_audio", False)
            and int(media.get("width", 0)) == self.config.width
            and int(media.get("height", 0)) == self.config.height
            and float(media.get("duration", 0)) >= duration - 0.75
        )

    def _music_path(self, clip: Clip) -> Path | None:
        if clip.music is not None:
            if not clip.music.is_file():
                raise ZeroError(f"{clip.name}: music file not found: {clip.music}")
            return clip.music
        configured = str(self.config.get("audio.music", "") or "").strip()
        if configured:
            path = self.config.resolve(configured)
            if not path.is_file():
                raise ZeroError(f"configured background music not found: {path}")
            return path
        return None

    def _captions(self, clip: Clip, source: SourceResult, work: Path, duration: float) -> tuple[list[Caption], str, list[str]]:
        warnings: list[str] = []
        if not bool(self.config.get("subtitles.enabled", True)):
            return [], "disabled", warnings
        mode = str(self.config.get("subtitles.mode", "auto") or "auto").lower()
        if mode == "off":
            return [], "off", warnings
        captions = captions_from_clip(clip)
        source_label = "manual"
        if captions and any(c.words for c in captions):
            source_label = "manual+word-timings"
        elif captions:
            source_label = "manual+estimated-karaoke" if self.config.get("subtitles.highlight_words", True) else "manual"

        if not captions and (clip.whisper or mode == "whisper"):
            if not whisper_available():
                warnings.append("Whisper captions requested but faster-whisper is not installed")
                return [], "whisper-unavailable", warnings
            audio_path = work / "captions.wav"
            try:
                run(extract_audio_args(
                    self.binaries.ffmpeg,  # type: ignore[arg-type]
                    str(source.path), source.trim_start, duration, str(audio_path),
                ), timeout=300)
                captions, detail = transcribe_with_whisper(
                    audio_path,
                    model_name=str(self.config.get("subtitles.whisper_model", "tiny") or "tiny"),
                    language=clip.language or str(self.config.get("subtitles.language", "") or ""),
                )
                source_label = f"faster-whisper:{detail.get('model', 'tiny')}"
            except Exception as exc:  # noqa: BLE001 - captions are optional; log honestly
                LOG.warning("Whisper transcription failed for %s: %s", clip.name, exc)
                warnings.append(f"Whisper transcription failed: {exc}")
                return [], "whisper-failed", warnings

        max_chars = int(self.config.get("subtitles.max_chars", 34) or 34)
        expanded: list[Caption] = []
        for caption in captions:
            expanded.extend(split_caption(caption, max_chars))
        clamped: list[Caption] = []
        for caption in expanded:
            start = clamp(caption.start, 0.0, duration)
            end = clamp(caption.end, 0.0, duration)
            if end - start < 0.08 or not caption.text.strip():
                continue
            clamped.append(Caption(start, end, caption.text, caption.words))
        if not clamped and source_label == "manual":
            source_label = "none"
        return clamped, source_label, warnings

    def _render_hash(self, clip: Clip, source: SourceResult, duration: float, crop: CropPlan,
                     captions_source: str, music: Path | None, title_png: Path | None) -> str:
        try:
            stat = source.path.stat()
            source_sig = [source.path.name, stat.st_size, round(stat.st_mtime, 3)]
        except OSError:
            source_sig = [source.path.name]
        payload = {
            "version": __version__,
            "clip": clip.raw,
            "trim": [source.trim_start, source.trim_end, duration],
            "source": source_sig,
            "crop": {"mode": crop.mode, "position": crop.position, "size": [crop.source, crop.target]},
            "captions": captions_source,
            "music": [str(music), music.stat().st_mtime if music else 0],
            "title": title_png.name if title_png else None,
            "video": self.config.get("video"),
            "titles": self.config.get("titles"),
            "effects": self.config.get("effects"),
            "audio": self.config.get("audio"),
            "subtitles": self.config.get("subtitles"),
        }
        return hashlib.sha1(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()

    def _compose_args(
        self,
        *,
        source: SourceResult,
        duration: float,
        crop: CropPlan,
        music: Path | None,
        title_png: Path | None,
        ass_name: str,
        with_subtitles: bool,
        output: Path,
        clip: Clip,
    ) -> list[str]:
        width, height, fps = self.config.width, self.config.height, self.config.fps
        args: list[str] = [
            self.binaries.ffmpeg,  # type: ignore[list-item]
            "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{source.trim_start:.3f}", "-t", f"{duration:.3f}",
            "-i", str(source.path),
        ]
        next_index = 1
        music_index: int | None = None
        if music is not None:
            args += ["-stream_loop", "-1", "-i", str(music)]
            music_index = next_index
            next_index += 1
        title_index: int | None = None
        if title_png is not None:
            args += ["-loop", "1", "-framerate", str(fps), "-i", str(title_png)]
            title_index = next_index

        zoom = float(self.config.get("effects.zoom", 0.06) or 0.0)
        easing = str(self.config.get("effects.easing", "ease_in_out") or "ease_in_out")
        fade_in = float(self.config.get("effects.fade_in", 0.3) or 0.0)
        fade_out = float(self.config.get("effects.fade_out", 0.3) or 0.0)
        video_chain = [
            f"fps={fps}",
            *crop.filters,
            *zoompan_filter(width=width, height=height, fps=fps,
                            frames=frames_for(duration, fps), zoom=zoom, easing=easing, mode="in"),
            *fade_filters(duration, fade_in, fade_out),
            "format=yuv420p",
        ]
        parts = [f"[0:v]{','.join(video_chain)}[base]"]
        current = "base"
        if title_index is not None:
            title_fades = title_fade_filters(
                duration,
                float(self.config.get("titles.fade_in", 0.35) or 0.0),
                float(self.config.get("titles.fade_out", 0.35) or 0.0),
            )
            title_chain = ["format=rgba", *title_fades]
            parts.append(f"[{title_index}:v]{','.join(title_chain)}[title]")
            parts.append(f"[{current}][title]overlay=0:0:format=auto[composed]")
            current = "composed"
        if with_subtitles:
            parts.append(f"[{current}]subtitles={ass_name},format=yuv420p[vout]")
        else:
            parts.append(f"[{current}]format=yuv420p[vout]")

        audio_plan = build_audio_plan(
            self.config, duration,
            has_source_audio=bool(source.media.get("has_audio")),
            music_present=music is not None,
            music_input_index=music_index or 1,
        )
        parts.extend(audio_plan.filters)

        args += [
            "-filter_complex", ";".join(parts),
            "-map", "[vout]", "-map", "[aout]",
            *video_encoder_args(self.config),
            "-pix_fmt", str(self.config.get("video.pixel_format", "yuv420p")),
            "-r", str(fps),
            "-c:a", str(self.config.get("video.audio_codec", "aac")),
            "-b:a", str(self.config.get("video.audio_bitrate", "192k")),
            "-ar", str(int(self.config.get("video.audio_rate", 48000))),
            "-ac", str(int(self.config.get("video.audio_channels", 2))),
            "-t", f"{duration:.3f}",
            "-movflags", "+faststart",
            "-metadata", f"title={clip.title}",
            str(output),
        ]
        return args
