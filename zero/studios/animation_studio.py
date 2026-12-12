"""Animation Studio — put the character into the picture, and keep it there."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..compositor import overlay_character, validate_character_presence
from ..errors import ValidationError
from .base import Studio


class AnimationStudio(Studio):
    def __init__(self, projects: Any) -> None:
        super().__init__(
            id="animation",
            title="Animation Studio",
            description="Composites the animated 3D character onto a rendered short.",
            capabilities=("overlay", "validate_presence", "pose_sequence"),
            tools=("FFmpeg overlay", "numpy", "Pillow"),
            notes="The exported file is re-opened and checked pixel by pixel.",
        )
        self.projects = projects

    def _sprite_dir(self, project_id: str, sprite_dir: str | None) -> Path:
        if sprite_dir:
            path = Path(sprite_dir)
            if (path / "character.json").is_file():
                return path
            raise ValidationError(f"no character manifest in {path}")
        project_dir = Path(self.projects.get(project_id).root)
        candidates = sorted((project_dir / "assets" / "character").glob("*/character.json"))
        if not candidates:
            raise ValidationError("render the character before animating it")
        return candidates[0].parent

    def composite(
        self,
        project_id: str,
        video: str,
        *,
        sprite_dir: str | None = None,
        fps: int = 30,
        out_path: str | None = None,
    ) -> dict[str, Any]:
        source = Path(video)
        if not source.is_file():
            raise ValidationError(f"video not found: {source}")
        sprites = self._sprite_dir(project_id, sprite_dir)
        project_dir = Path(self.projects.get(project_id).root)
        target = Path(out_path) if out_path else (
            project_dir / "renders" / f"{source.stem}_character.mp4"
        )
        composition = overlay_character(source, sprites, target, fps=fps)
        return {
            "video": str(target),
            "region": composition["region"],
            "composition": str(target.parent / "character_overlay.json"),
            "source": str(source),
            "sprite_dir": str(sprites),
        }

    def check(self, video: str, *, samples: int = 6) -> dict[str, Any]:
        return validate_character_presence(video, samples=samples)

    def pose_manifest(self, project_id: str, sprite_dir: str | None = None) -> dict[str, Any]:
        sprites = self._sprite_dir(project_id, sprite_dir)
        return json.loads((sprites / "character.json").read_text(encoding="utf-8"))
