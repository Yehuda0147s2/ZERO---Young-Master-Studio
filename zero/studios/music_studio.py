"""Music Studio — original, sample-free audio with provenance."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..music import compose
from .base import Studio


class MusicStudio(Studio):
    def __init__(self, projects: Any) -> None:
        super().__init__(
            id="music",
            title="Music Studio",
            description="Synthesises original beds from oscillators and noise, with a provenance record.",
            capabilities=("compose", "provenance", "loudness_report"),
            tools=("numpy synthesis", "stdlib wave writer"),
            notes="No samples, no borrowed melodies, no artist imitation.",
        )
        self.projects = projects

    def create(
        self,
        project_id: str,
        *,
        bpm: int = 92,
        bars: int = 8,
        key: str = "A",
        mode: str = "minor",
        style: str = "cinematic",
        seed: int = 7,
        name: str = "original_bed",
    ) -> dict[str, Any]:
        project_dir = Path(self.projects.get(project_id).root)
        target = project_dir / "assets" / "music" / f"{name}.wav"
        composition = compose(
            target, bpm=bpm, bars=bars, key=key, mode=mode, style=style, seed=seed
        )
        manifest = composition.to_dict()
        manifest["project_id"] = project_id
        manifest["usage_note"] = (
            "Original synthesis generated for this project. Keep this manifest with any "
            "published edit so the audio's origin stays auditable."
        )
        (target.parent / f"{name}.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
        return manifest

    def provenance(self, path: str) -> dict[str, Any]:
        target = Path(path)
        manifest = target.with_suffix(".json")
        if manifest.is_file():
            return json.loads(manifest.read_text(encoding="utf-8"))
        return {
            "path": str(target),
            "provenance": {
                "origin": "unknown — no manifest found",
                "license": "unverified",
                "warning": "Do not publish until the licence is confirmed.",
            },
        }
