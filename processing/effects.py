"""FFmpeg filter construction for motion, fades, and safe durations."""

from __future__ import annotations

import math
from typing import Any

from .utils import ZeroError, clamp, format_float

EASINGS = ("linear", "ease_in", "ease_out", "ease_in_out", "breathing")


def _eased(name: str, p: str) -> str:
    name = (name or "linear").lower()
    if name == "linear":
        return p
    if name == "ease_in":
        return f"pow({p},3)"
    if name == "ease_out":
        return f"1-pow(1-({p}),3)"
    if name == "ease_in_out":
        return f"({p})*({p})*(3-2*({p}))"
    if name == "breathing":
        return f"0.5-0.5*cos(2*PI*({p}))"
    raise ZeroError(f"unknown easing {name!r}; use one of {EASINGS}")


def easing_expression(name: str, t_expr: str = "p") -> str:
    return _eased(name, t_expr)


def zoompan_filter(
    *,
    width: int,
    height: int,
    fps: int,
    frames: int,
    zoom: float,
    easing: str = "ease_in_out",
    mode: str = "in",
) -> list[str]:
    """Smooth center zoom built on FFmpeg zoompan (one output frame per input)."""
    if frames <= 0 or fps <= 0:
        raise ZeroError("zoompan needs positive frames and fps")
    zoom = max(0.0, float(zoom))
    if zoom <= 0.0001:
        return []
    p = f"min(max((on+1)/{frames},0),1)"
    eased = _eased(easing, p)
    if mode == "out":
        z = f"1+{zoom:.4f}*(1-({eased}))"
    else:
        z = f"1+{zoom:.4f}*({eased})"
    return [
        (
            f"zoompan=z='{z}':"
            "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d=1:s={width}x{height}:fps={fps}"
        ),
        "setsar=1",
    ]


def fade_filters(duration: float, fade_in: float, fade_out: float) -> list[str]:
    """Fade durations, clamped so short clips stay valid."""
    if duration <= 0:
        return []
    half = duration / 2.0
    fade_in = clamp(float(fade_in), 0.0, half)
    fade_out = clamp(float(fade_out), 0.0, half)
    filters: list[str] = []
    if fade_in >= 0.02:
        filters.append(f"fade=t=in:st=0:d={format_float(fade_in)}")
    if fade_out >= 0.02:
        start = max(0.0, duration - fade_out)
        filters.append(f"fade=t=out:st={format_float(start)}:d={format_float(fade_out)}")
    return filters


def title_fade_filters(duration: float, fade_in: float, fade_out: float) -> list[str]:
    """Alpha fades for an RGBA title overlay."""
    filters = fade_filters(duration, fade_in, fade_out)
    return [f + ":alpha=1" if f.startswith("fade=") else f for f in filters]


def speed_factor(value: Any, default: float = 1.0) -> float:
    try:
        factor = float(value)
    except (TypeError, ValueError):
        return default
    return clamp(factor, 0.25, 4.0)


def atempo_chain(factor: float) -> list[str]:
    """FFmpeg atempo only accepts 0.5..2.0 per instance; chain if needed."""
    factor = clamp(float(factor), 0.25, 4.0)
    filters: list[str] = []
    remaining = factor
    while remaining > 2.0:
        filters.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        filters.append("atempo=0.5")
        remaining /= 0.5
    filters.append(f"atempo={format_float(remaining)}")
    return filters


def frames_for(duration: float, fps: int) -> int:
    return max(1, int(round(float(duration) * int(fps))))


def contains_nan(values: list[float]) -> bool:
    return any(not math.isfinite(float(v)) for v in values)
