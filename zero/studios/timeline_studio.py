"""Timeline Studio — the shared edit decision list every studio reads."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..errors import ValidationError
from .base import Studio


class TimelineStudio(Studio):
    def __init__(self, projects: Any, assets: Any) -> None:
        super().__init__(
            id="timeline",
            title="Timeline Studio",
            description="Maintains the shared timeline: ordered clips, markers and duration.",
            capabilities=("read", "write", "add_clip", "validate"),
            tools=("json", "sqlite"),
            notes="Timeline is stored as timeline.json inside the project folder.",
        )
        self.projects = projects
        self.assets = assets

    def read(self, project_id: str) -> dict[str, Any]:
        timeline = self.projects.read_json(project_id, "timeline.json")
        return {**timeline, "computed_duration": self.duration(timeline)}

    @staticmethod
    def duration(timeline: dict[str, Any]) -> float:
        total = 0.0
        for track in timeline.get("tracks") or []:
            for clip in track.get("clips") or []:
                total += float(clip.get("duration") or 0.0)
        return round(total, 3)

    def add_clip(
        self,
        project_id: str,
        asset_id: str,
        *,
        start: float = 0.0,
        duration: float = 0.0,
        label: str = "",
        track_id: str = "v1",
    ) -> dict[str, Any]:
        asset = self.assets.get(asset_id)
        if asset.project_id != project_id:
            raise ValidationError("asset belongs to a different project")
        length = float(duration or asset.duration)
        if length <= 0:
            raise ValidationError("clip duration must be greater than zero")
        if start < 0 or (asset.duration and start + length > asset.duration + 0.05):
            raise ValidationError("clip range is outside the asset's duration")

        timeline = self.projects.read_json(project_id, "timeline.json")
        tracks = timeline.setdefault("tracks", [])
        track = next((t for t in tracks if t.get("id") == track_id), None)
        if track is None:
            track = {"id": track_id, "kind": "video", "clips": []}
            tracks.append(track)
        clip = {
            "asset_id": asset_id,
            "path": asset.path,
            "start": round(float(start), 3),
            "duration": round(length, 3),
            "label": label or Path(asset.path).stem,
        }
        track.setdefault("clips", []).append(clip)
        timeline["duration"] = self.duration(timeline)
        self.projects.write_json(project_id, "timeline.json", timeline)
        return {"timeline": timeline, "clip": clip}

    def clear(self, project_id: str) -> dict[str, Any]:
        timeline = self.projects.read_json(project_id, "timeline.json")
        timeline["tracks"] = []
        timeline["markers"] = []
        timeline["duration"] = 0.0
        self.projects.write_json(project_id, "timeline.json", timeline)
        return timeline

    def validate(self, project_id: str) -> dict[str, Any]:
        timeline = self.projects.read_json(project_id, "timeline.json")
        know = {a.id for a in self.assets.list(project_id)}
        problems: list[str] = []
        for track in timeline.get("tracks") or []:
            for index, clip in enumerate(track.get("clips") or []):
                if clip.get("asset_id") not in know:
                    problems.append(f"{track.get('id')}[{index}] references a missing asset")
                if float(clip.get("duration") or 0) <= 0:
                    problems.append(f"{track.get('id')}[{index}] has no duration")
        return {
            "ok": not problems,
            "problems": problems,
            "duration": self.duration(timeline),
            "tracks": len(timeline.get("tracks") or []),
        }
