"""Numeric frame inspection for exported video.

These are measurements, not opinions: pixel statistics that catch a render that
technically decoded but looks wrong — black frames, letterboxing, a missing
title, captions that never appeared.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import numpy as np

from .core.media import ffmpeg_path, probe


def sample_frames(video: Path | str, count: int = 6, width: int = 240) -> list[tuple[float, np.ndarray]]:
    """Return ``(timestamp, rgb_array)`` pairs scaled to ``width``."""
    info = probe(video)
    duration = float(info["duration"])
    if duration <= 0:
        return []
    height = max(2, int(round(width * (info["height"] or 16) / (info["width"] or 9))))
    frames: list[tuple[float, np.ndarray]] = []
    for index in range(max(1, count)):
        timestamp = round(duration * (index + 0.5) / count, 3)
        cmd = [
            ffmpeg_path(), "-hide_banner", "-loglevel", "error",
            "-ss", f"{timestamp:.3f}", "-i", str(video), "-frames:v", "1",
            "-vf", f"scale={width}:{height}:flags=area",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ]
        proc = subprocess.run(cmd, capture_output=True, timeout=120)
        expected = width * height * 3
        if proc.returncode != 0 or len(proc.stdout) < expected:
            continue
        frames.append(
            (timestamp, np.frombuffer(proc.stdout[:expected], dtype=np.uint8).reshape((height, width, 3)))
        )
    return frames


def luminance(frame: np.ndarray) -> np.ndarray:
    return frame.astype(np.float32) @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def bars(frame: np.ndarray, edge: int = 2, uniform: float = 6.0, dark: float = 40.0) -> dict[str, bool]:
    """Detect letterbox / pillarbox by uniform dark edge rows and columns."""
    luma = luminance(frame)
    h, w = luma.shape
    edge = max(1, min(edge, h // 8, w // 8))
    top = luma[:edge, :]
    bottom = luma[h - edge :, :]
    left = luma[:, :edge]
    right = luma[:, w - edge :]

    def uniform_dark(block: np.ndarray) -> bool:
        return float(block.std()) < uniform and float(block.mean()) < dark

    return {
        "letterbox": uniform_dark(top) and uniform_dark(bottom),
        "pillarbox": uniform_dark(left) and uniform_dark(right),
        "top": uniform_dark(top),
        "bottom": uniform_dark(bottom),
        "left": uniform_dark(left),
        "right": uniform_dark(right),
    }


def exposure(frame: np.ndarray) -> dict[str, float]:
    luma = luminance(frame)
    return {
        "mean": round(float(luma.mean()), 2),
        "p99": round(float(np.percentile(luma, 99)), 2),
        "dark_fraction": round(float((luma < 12).mean()), 4),
    }


def text_band(frame: np.ndarray, band: tuple[float, float] = (0.80, 0.90), bright: float = 200.0) -> float:
    """Fraction of near-white pixels inside a horizontal band."""
    luma = luminance(frame)
    h = luma.shape[0]
    lo = int(h * band[0])
    hi = max(lo + 1, int(h * band[1]))
    return round(float((luma[lo:hi, :] > bright).mean()), 4)


def analyse(video: Path | str, *, samples: int = 6) -> dict[str, Any]:
    """Full numeric report for one exported file."""
    info = probe(video)
    frames = sample_frames(video, samples)
    if not frames:
        return {"video": str(video), "probe": info, "ok": False, "problems": ["no decodable frames"]}

    problems: list[str] = []
    bar_hits = 0
    dark_hits = 0
    text_hits = 0
    exposures: list[dict[str, float]] = []
    for _, frame in frames:
        edges = bars(frame)
        if edges["letterbox"] or edges["pillarbox"]:
            bar_hits += 1
        exp = exposure(frame)
        exposures.append(exp)
        if exp["p99"] < 40 or exp["mean"] < 8:
            dark_hits += 1
        if text_band(frame) > 0.002:
            text_hits += 1

    if bar_hits:
        problems.append(f"{bar_hits}/{len(frames)} sampled frames show letterbox or pillarbox bars")
    if dark_hits:
        problems.append(f"{dark_hits}/{len(frames)} sampled frames are dark or blank")
    if text_hits == 0:
        problems.append("no bright text band detected in the caption area")

    return {
        "video": str(video),
        "probe": info,
        "frames_sampled": len(frames),
        "bars_frames": bar_hits,
        "dark_frames": dark_hits,
        "caption_frames": text_hits,
        "exposure": exposures,
        "problems": problems,
        "ok": not problems,
    }
