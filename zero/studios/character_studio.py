"""Character Studio — define and render the Young Master."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..character import (
    SPRITE_FRAMES,
    SPRITE_HEIGHT,
    SPRITE_WIDTH,
    CharacterSpec,
    quality_spec,
    triangle_count,
    write_sprite_sheet,
)
from ..errors import ValidationError
from .base import Studio


class CharacterStudio(Studio):
    def __init__(self, projects: Any, config: Any) -> None:
        super().__init__(
            id="character",
            title="Character Studio",
            description="Builds the Young Master's 3D mesh, palette and pose sheet.",
            capabilities=("define", "render_poses", "palette"),
            tools=("numpy software renderer", "Pillow"),
            notes="Geometry is generated locally; no external 3D package is required.",
        )
        self.projects = projects
        self.config = config

    # ------------------------------------------------------------------ spec
    def load_spec(self, project_id: str) -> CharacterSpec:
        project_dir = Path(self.projects.get(project_id).root)
        path = project_dir / "character.json"
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            return CharacterSpec.from_dict(data.get("character") or data)
        return CharacterSpec()

    def define(self, project_id: str, **overrides: Any) -> dict[str, Any]:
        spec = CharacterSpec.from_dict({**self.load_spec(project_id).to_dict(), **overrides})
        document = {
            "character": spec.to_dict(),
            "palette": spec.palette(),
            "triangles": triangle_count(spec),
            "brand": "Young Master",
        }
        self.projects.write_json(project_id, "character.json", document)
        return document

    # ------------------------------------------------------------------ render
    def render(
        self,
        project_id: str,
        *,
        frames: int = SPRITE_FRAMES,
        width: int = SPRITE_WIDTH,
        height: int = SPRITE_HEIGHT,
        tag: str = "young-master",
        quality: str = "final",
    ) -> dict[str, Any]:
        if frames < 1 or width < 32 or height < 32:
            raise ValidationError("frames, width and height must be positive")
        project_dir = Path(self.projects.get(project_id).root)
        out_dir = project_dir / "assets" / "character" / tag
        try:
            spec = quality_spec(self.load_spec(project_id), quality)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        manifest = write_sprite_sheet(spec, out_dir, frames=frames, width=width, height=height)
        self.projects.write_json(
            project_id,
            "character.json",
            {
                "character": spec.to_dict(),
                "palette": spec.palette(),
                "sprite_dir": str(out_dir),
                "frames": manifest["frames"],
                "size": [manifest["width"], manifest["height"]],
            },
        )
        return {
            "sprite_dir": str(out_dir),
            "manifest": str(out_dir / "character.json"),
            "frames": manifest["frames"],
            "size": [manifest["width"], manifest["height"]],
            "palette": manifest["palette"],
            "render_seconds": manifest.get("render_seconds"),
            "quality": manifest.get("quality"),
            "preview": manifest["frame_paths"][0],
            "triangles": triangle_count(spec),
        }
