"""Quality Studio — the measured gate every deliverable passes through."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..errors import ValidationError
from ..quality import QualityCentre, QualityPolicy
from .base import Studio


class QualityStudio(Studio):
    def __init__(self, projects: Any, policy: QualityPolicy | None = None) -> None:
        super().__init__(
            id="quality",
            title="Quality Centre",
            description="Checks decode, geometry, frame statistics, loudness and character presence.",
            capabilities=("assess", "character_presence", "frame_scan", "loudness"),
            tools=("FFprobe", "FFmpeg ebur128", "numpy", "Pillow"),
            notes="Hard failures block a PASS; soft issues are reported as warnings.",
        )
        self.projects = projects
        self.centre = QualityCentre(policy or QualityPolicy())

    def assess(
        self,
        video: str,
        *,
        character: bool | None = None,
        caption: bool | None = None,
        expected_fps: int | None = None,
        expected_size: tuple[int, int] | None = None,
    ) -> dict[str, Any]:
        if not Path(video).is_file():
            raise ValidationError(f"video not found: {video}")
        report = self.centre.assess(
            video,
            character=character,
            caption=caption,
            expected_fps=expected_fps,
            expected_size=expected_size,
        )
        return report.to_dict()

    def gate(self, reports: list[dict[str, Any]]) -> dict[str, Any]:
        failed = [r for r in reports if r.get("verdict") != "PASS"]
        return {
            "passed": not failed,
            "verdict": "PASS" if not failed else "FAIL",
            "checked": len(reports),
            "failed": [r.get("video") for r in failed],
            "scores": [r.get("score") for r in reports],
        }
