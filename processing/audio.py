"""Audio filter graph construction: gameplay bed, optional music, fades, loudness."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .utils import clamp, format_float


@dataclass
class AudioPlan:
    filters: list[str]
    output_label: str
    has_source_audio: bool
    music: bool
    normalize: bool
    detail: str
    warnings: list[str] = field(default_factory=list)


def _fade_pair(duration: float, fade_in: float, fade_out: float) -> list[str]:
    filters: list[str] = []
    half = duration / 2 if duration > 0 else 0
    fade_in = clamp(fade_in, 0.0, half)
    fade_out = clamp(fade_out, 0.0, half)
    if fade_in >= 0.02:
        filters.append(f"afade=t=in:st=0:d={format_float(fade_in)}")
    if fade_out >= 0.02:
        filters.append(f"afade=t=out:st={format_float(max(0.0, duration - fade_out))}:d={format_float(fade_out)}")
    return filters


def build_audio_plan(
    config: Any,
    duration: float,
    *,
    has_source_audio: bool,
    music_present: bool,
    music_input_index: int = 1,
) -> AudioPlan:
    """Build filter parts that end in a single ``[aout]`` label.

    The main input is always ``[0:a]`` when present. Music, if used, is the
    input at ``music_input_index`` and is looped by the caller.
    """
    duration = max(0.05, float(duration))
    normalize = bool(config.get("audio.normalize", True))
    gameplay_volume = clamp(float(config.get("audio.gameplay_volume", 1.0) or 1.0), 0.0, 4.0)
    music_volume = clamp(float(config.get("audio.music_volume", 0.15) or 0.15), 0.0, 4.0)
    fade_in = float(config.get("audio.fade_in", 0.4) or 0.0)
    fade_out = float(config.get("audio.fade_out", 0.6) or 0.0)
    lufs = float(config.get("audio.loudness_lufs", -14.0) or -14.0)
    true_peak = float(config.get("audio.true_peak", -1.5) or -1.5)

    parts: list[str] = []
    if has_source_audio:
        chain = [f"aresample=48000", f"volume={gameplay_volume:.3f}", *_fade_pair(duration, fade_in, fade_out)]
        parts.append(f"[0:a]{','.join(chain)}[voice]")
        base = "voice"
    else:
        parts.append(
            f"anullsrc=channel_layout=stereo:sample_rate=48000,atrim=duration={format_float(duration)}[voice]"
        )
        base = "voice"

    if music_present:
        music_chain = [
            f"[{music_input_index}:a]aresample=48000",
            f"volume={music_volume:.3f}",
            *_fade_pair(duration, min(fade_in, 1.0), min(fade_out, 1.5)),
            f"atrim=duration={format_float(duration)}",
            "asetpts=PTS-STARTPTS",
        ]
        parts.append(",".join(music_chain) + "[bgm]")
        parts.append("[voice][bgm]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[mixed]")
        base = "mixed"

    final_chain: list[str] = []
    if normalize:
        final_chain.append(f"loudnorm=I={lufs:g}:TP={true_peak:g}:LRA=11")
    final_chain.append(f"apad=whole_dur={format_float(duration)}")
    final_chain.append("atrim=duration=" + format_float(duration))
    parts.append(f"[{base}]{','.join(final_chain)}[aout]")

    detail = "source audio" if has_source_audio else "silent bed (no source audio)"
    if music_present:
        detail += " + looped music"
    detail += " + loudness normalisation" if normalize else " + no normalisation"
    return AudioPlan(
        filters=parts,
        output_label="aout",
        has_source_audio=has_source_audio,
        music=music_present,
        normalize=normalize,
        detail=detail,
    )


def extract_audio_args(ffmpeg: str, source: str, start: float, duration: float, target: str) -> list[str]:
    return [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.05, duration):.3f}",
        "-i", source, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", target,
    ]
