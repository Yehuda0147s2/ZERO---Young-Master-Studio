"""The Quality Centre.

Every render can be measured before it is shown to the user or offered for
publishing. Checks are split into hard failures (the render is broken) and
warnings (the render works but something is off).
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from . import framecheck
from .compositor import validate_character_presence
from .core.media import ffmpeg_path, probe


def measure_loudness(video: Path | str) -> dict[str, Any]:
    """Integrated loudness via FFmpeg's EBU R128 filter."""
    cmd = [
        ffmpeg_path(), "-hide_banner", "-nostats", "-i", str(video),
        "-map", "0:a:0?", "-af", "ebur128=peak=true", "-f", "null", "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    text = (proc.stderr or "") + (proc.stdout or "")
    integrated = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", text)
    peak = re.findall(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", text)
    if not integrated:
        return {"available": False, "lufs": None, "peak_dbfs": None,
                "detail": "no audio stream or loudness unavailable"}
    return {
        "available": True,
        "lufs": float(integrated[-1]),
        "peak_dbfs": float(peak[-1]) if peak else None,
        "detail": "measured with ebur128",
    }


@dataclass
class QualityPolicy:
    """Thresholds for a vertical short."""

    min_duration: float = 1.0
    max_duration: float = 180.0
    min_width: int = 540
    min_height: int = 960
    min_fps: float = 24.0
    loudness_range: tuple[float, float] = (-18.0, -8.0)
    require_audio: bool = False
    require_character: bool = False
    require_caption: bool = False
    min_character_match: float = 0.55

    def to_dict(self) -> dict[str, Any]:
        return {
            "min_duration": self.min_duration,
            "max_duration": self.max_duration,
            "min_width": self.min_width,
            "min_height": self.min_height,
            "min_fps": self.min_fps,
            "loudness_range": list(self.loudness_range),
            "require_audio": self.require_audio,
            "require_character": self.require_character,
            "require_caption": self.require_caption,
            "min_character_match": self.min_character_match,
        }


@dataclass
class QualityReport:
    video: str
    verdict: str = "FAIL"
    score: float = 0.0
    checks: list[dict[str, Any]] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def add(self, name: str, ok: bool, detail: str, *, warning: bool = False) -> None:
        self.checks.append({"check": name, "ok": bool(ok), "detail": detail,
                            "severity": "warning" if warning else "error"})
        if not ok:
            (self.warnings if warning else self.failures).append(f"{name}: {detail}")

    def finalise(self, policy: QualityPolicy) -> "QualityReport":
        errors = [c for c in self.checks if not c["ok"] and c["severity"] == "error"]
        warnings = [c for c in self.checks if not c["ok"] and c["severity"] == "warning"]
        total = max(1, len(self.checks))
        self.score = round(100.0 * (len(self.checks) - len(errors) - 0.5 * len(warnings)) / total, 1)
        self.verdict = "PASS" if not errors else "FAIL"
        return self

    def to_dict(self) -> dict[str, Any]:
        return {
            "video": self.video,
            "verdict": self.verdict,
            "score": self.score,
            "checks": self.checks,
            "failures": self.failures,
            "warnings": self.warnings,
        }


class QualityCentre:
    """Runs the full checklist against a finished render."""

    def __init__(self, policy: QualityPolicy | None = None) -> None:
        self.policy = policy or QualityPolicy()

    def assess(
        self,
        video: Path | str,
        *,
        character: bool | None = None,
        caption: bool | None = None,
        expected_fps: int | None = None,
        expected_size: tuple[int, int] | None = None,
    ) -> QualityReport:
        path = Path(video)
        report = QualityReport(video=str(path))
        if not path.is_file():
            report.add("exists", False, "file not found")
            return report.finalise(self.policy)

        info = probe(path)
        report.add("decodes", info["ok"], info.get("error") or "readable by FFprobe")
        report.add("has_video", info["has_video"], "video stream present")
        report.add(
            "duration",
            self.policy.min_duration <= info["duration"] <= self.policy.max_duration,
            f"{info['duration']:.2f}s (allowed {self.policy.min_duration}-{self.policy.max_duration}s)",
        )
        width, height = int(info["width"]), int(info["height"])
        if expected_size:
            report.add(
                "resolution",
                (width, height) == tuple(expected_size),
                f"{width}x{height} (expected {expected_size[0]}x{expected_size[1]})",
            )
        else:
            report.add(
                "resolution",
                width >= self.policy.min_width and height >= self.policy.min_height,
                f"{width}x{height}",
            )
        report.add(
            "vertical",
            height >= width,
            f"{width}x{height} readable in portrait",
            warning=True,
        )
        target_fps = float(expected_fps or self.policy.min_fps)
        report.add("frame_rate", info["fps"] >= target_fps - 0.01, f"{info['fps']} fps")
        report.add("video_codec", bool(info["video_codec"]), info["video_codec"] or "missing")
        if self.policy.require_audio or info["has_audio"]:
            report.add("audio_stream", info["has_audio"], info["audio_codec"] or "no audio stream")

        loudness = measure_loudness(path)
        if loudness["available"]:
            low, high = self.policy.loudness_range
            report.add(
                "loudness",
                low <= float(loudness["lufs"]) <= high,
                f"{loudness['lufs']} LUFS (target {low}..{high})",
                warning=True,
            )
        else:
            report.add("loudness", not self.policy.require_audio, loudness["detail"], warning=True)

        numeric = framecheck.analyse(path)
        report.add("frame_bars", numeric["bars_frames"] == 0,
                   f"{numeric['bars_frames']}/{numeric['frames_sampled']} frames with bars")
        report.add("frame_exposure", numeric["dark_frames"] == 0,
                   f"{numeric['dark_frames']}/{numeric['frames_sampled']} dark frames")
        wants_caption = self.policy.require_caption if caption is None else caption
        if wants_caption:
            report.add("caption_band", numeric["caption_frames"] > 0,
                       f"text detected in {numeric['caption_frames']}/{numeric['frames_sampled']} frames")

        wants_character = self.policy.require_character if character is None else character
        if wants_character:
            try:
                presence = validate_character_presence(
                    path, threshold=self.policy.min_character_match
                )
                report.add(
                    "character_visible",
                    presence["passed"],
                    f"worst match {presence['worst_match']} (threshold "
                    f"{presence['threshold']}); {presence['method']}",
                )
            except FileNotFoundError as exc:
                report.add("character_visible", False, str(exc))
        return report.finalise(self.policy)


def assess_many(paths: Iterable[Path | str], policy: QualityPolicy | None = None,
                **kwargs: Any) -> list[dict[str, Any]]:
    centre = QualityCentre(policy)
    return [centre.assess(path, **kwargs).to_dict() for path in paths]
