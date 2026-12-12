"""Aspect-ratio-safe vertical cropping.

The default path is a deterministic center/offset crop. ``crop.mode: subject``
uses an honest motion-centroid heuristic (OpenCV frame differencing) to pick a
single, clamped horizontal framing position for the clip. It is *not* face
detection or per-frame tracking, and it always falls back to center.
"""

from __future__ import annotations

import logging
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .utils import ZeroError, clamp, even

LOG = logging.getLogger("zero")

POSITION_MODES = {"left": 0.12, "center": 0.5, "right": 0.88}
VALID_MODES = {"center", "left", "right", "position", "subject"}


@dataclass
class CropPlan:
    filters: list[str]
    source: tuple[int, int]
    target: tuple[int, int]
    scaled: tuple[int, int]
    offset: tuple[int, int]
    position: float
    mode: str
    detail: str
    warnings: list[str] = field(default_factory=list)


def resolve_position(mode: str, position: float = 0.5,
                     analyzer: Callable[[], tuple[float, str]] | None = None) -> tuple[float, str]:
    mode = (mode or "center").lower()
    if mode not in VALID_MODES:
        raise ZeroError(f"unknown crop mode {mode!r}; use one of {sorted(VALID_MODES)}")
    if mode in POSITION_MODES:
        return POSITION_MODES[mode], f"crop mode {mode}"
    if mode == "position":
        return clamp(float(position), 0.0, 1.0), f"configured position {clamp(float(position), 0.0, 1.0):.2f}"
    # subject
    if analyzer is None:
        return 0.5, "content-aware crop unavailable (no analyzer); centered fallback"
    try:
        value, detail = analyzer()
        return clamp(float(value), 0.05, 0.95), detail
    except Exception as exc:  # noqa: BLE001 - analysis must never block a render
        LOG.warning("content-aware crop failed (%s); using center", exc)
        return 0.5, f"content-aware crop failed ({exc}); centered fallback"


def compute_crop(
    source_w: int,
    source_h: int,
    target_w: int = 1080,
    target_h: int = 1920,
    position: float = 0.5,
) -> CropPlan:
    if source_w <= 0 or source_h <= 0:
        raise ZeroError(f"invalid source dimensions: {source_w}x{source_h}")
    if target_w <= 0 or target_h <= 0 or target_w % 2 or target_h % 2:
        raise ZeroError(f"target dimensions must be positive even numbers: {target_w}x{target_h}")
    position = clamp(float(position), 0.0, 1.0)
    src_ratio = source_w / source_h
    dst_ratio = target_w / target_h

    if abs(src_ratio - dst_ratio) < 1e-6:
        return CropPlan(
            filters=[f"scale={target_w}:{target_h}:flags=lanczos", "setsar=1"],
            source=(source_w, source_h), target=(target_w, target_h),
            scaled=(target_w, target_h), offset=(0, 0), position=position,
            mode="exact", detail="source already matches the target aspect ratio",
        )

    if src_ratio > dst_ratio:
        # Wider than 9:16: scale to target height, crop horizontally.
        scaled_w = even(source_w * target_h / source_h)
        scaled_w = max(scaled_w, target_w)
        x = even(clamp(round((scaled_w - target_w) * position), 0, scaled_w - target_w))
        filters = [
            f"scale={scaled_w}:{target_h}:flags=lanczos",
            f"crop={target_w}:{target_h}:{x}:0",
            "setsar=1",
        ]
        return CropPlan(
            filters=filters, source=(source_w, source_h), target=(target_w, target_h),
            scaled=(scaled_w, target_h), offset=(x, 0), position=position,
            mode="horizontal", detail=f"scaled {scaled_w}x{target_h}, horizontal crop x={x}",
        )

    # Taller/narrower than 9:16: scale to target width, crop vertically.
    scaled_h = even(source_h * target_w / source_w)
    scaled_h = max(scaled_h, target_h)
    y = even(clamp(round((scaled_h - target_h) * position), 0, scaled_h - target_h))
    filters = [
        f"scale={target_w}:{scaled_h}:flags=lanczos",
        f"crop={target_w}:{target_h}:0:{y}",
        "setsar=1",
    ]
    return CropPlan(
        filters=filters, source=(source_w, source_h), target=(target_w, target_h),
        scaled=(target_w, scaled_h), offset=(0, y), position=position,
        mode="vertical", detail=f"scaled {target_w}x{scaled_h}, vertical crop y={y}",
    )


def analyze_dominant_subject(path: str | Path, *, sample_frames: int = 48) -> tuple[float, str]:
    """Return a clamped horizontal framing position from frame-difference motion.

    This is a coarse heuristic: the centroid of changing pixels across sampled
    frames. Camera motion moves the centroid too, so results are deliberately
    clamped and the fallback is always center.
    """
    try:
        import cv2  # type: ignore
    except ImportError as exc:
        raise ZeroError("OpenCV is not installed (pip install opencv-python-headless)") from exc

    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ZeroError(f"could not open video for analysis: {path}")
    try:
        total = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        step = max(1, total // sample_frames) if total > 0 else 1
        centroids: list[float] = []
        previous = None
        index = 0
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            if index % step:
                index += 1
                continue
            index += 1
            height, width = frame.shape[:2]
            if width <= 0 or height <= 0:
                continue
            resized = cv2.resize(frame, (320, max(1, round(320 * height / width))))
            gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
            if previous is None:
                previous = gray
                continue
            diff = cv2.absdiff(gray, previous)
            previous = gray
            _, mask = cv2.threshold(diff, 18, 255, cv2.THRESH_BINARY)
            if float(mask.mean()) < 0.8:
                continue
            moments = cv2.moments(mask)
            if moments["m00"] <= 0:
                continue
            centroids.append((moments["m10"] / moments["m00"]) / mask.shape[1])
            if total <= 0 and len(centroids) >= sample_frames:
                break
    finally:
        capture.release()

    if not centroids:
        return 0.5, "no dominant motion found; centered framing"
    value = clamp(float(statistics.median(centroids)), 0.1, 0.9)
    return value, f"motion-centroid framing at {value:.2f} ({len(centroids)} samples)"


def plan_crop(media: dict[str, Any], config: Any, *, source_path: Path | None = None) -> CropPlan:
    mode = str(config.get("crop.mode", "center") or "center")
    position = float(config.get("crop.position", 0.5) or 0.5)
    analyzer = None
    if mode == "subject" and source_path is not None:
        analyzer = lambda: analyze_dominant_subject(source_path)  # noqa: E731
    resolved, detail = resolve_position(mode, position, analyzer)
    plan = compute_crop(
        int(media["width"]), int(media["height"]),
        int(config.get("video.width", 1080)), int(config.get("video.height", 1920)),
        resolved,
    )
    plan.mode = mode
    plan.detail = f"{detail}; {plan.detail}"
    if mode == "subject":
        plan.warnings.append(
            "content-aware crop is a motion-centroid heuristic (static per clip), not face tracking"
        )
    return plan
