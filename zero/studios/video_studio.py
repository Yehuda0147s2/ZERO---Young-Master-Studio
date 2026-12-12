"""Video Studio — vertical rendering and compilation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..backgrounds import animate_background, generate_background
from ..errors import ValidationError
from ..render_video import ShortSpec, concat_shorts, render_short
from ..templates import make_cards
from .base import Studio


class VideoStudio(Studio):
    def __init__(self, projects: Any, assets: Any) -> None:
        super().__init__(
            id="video",
            title="Video Studio",
            description="Renders 9:16 clips with title cards, burnt captions and audio.",
            capabilities=("render", "compile", "probe", "background", "cards"),
            tools=("FFmpeg", "Pillow", "processing caption and title builders"),
            notes="Every render is probed; duration and resolution are asserted.",
        )
        self.projects = projects
        self.assets = assets

    def render(
        self,
        project_id: str,
        source: str,
        spec: dict[str, Any] | None = None,
        *,
        out_name: str = "",
    ) -> dict[str, Any]:
        src = Path(source)
        if not src.is_file():
            raise ValidationError(f"source video not found: {src}")
        params = dict(spec or {})
        if "captions" in params:
            params["captions"] = [tuple(c) for c in params["captions"]]
        short = ShortSpec(**params)
        project_dir = Path(self.projects.get(project_id).root)
        name = out_name or f"{src.stem}_vertical.mp4"
        target = project_dir / "renders" / name
        report = render_short(src, target, short)
        if not report["resolution_ok"]:
            raise ValidationError(
                f"render produced {report['media']['width']}x{report['media']['height']}"
            )
        return report

    def background(
        self,
        project_id: str,
        *,
        palette: str = "",
        recipe: str = "gradient",
        seed: int = 7,
        seconds: float = 0.0,
        source: str = "",
        width: int = 1080,
        height: int = 1920,
    ) -> dict[str, Any]:
        """Generate a palette-linked background still (and clip if animated)."""
        project_dir = Path(self.projects.get(project_id).root)
        out_dir = project_dir / "renders" / "backgrounds"
        try:
            info = generate_background(
                out_dir / f"bg_{palette or 'creator_vivid'}_{recipe}_{int(seed)}.png",
                palette=palette, recipe=recipe, seed=int(seed),
                width=int(width), height=int(height), source=source,
            )
        except ValueError as exc:
            # backgrounds raise ValidationError (a ZeroError); keep its message.
            raise ValidationError(str(exc)) from exc
        result = dict(info)
        result["video"] = ""
        if seconds and float(seconds) > 0:
            clip = out_dir / f"bg_{palette or 'creator_vivid'}_{recipe}_{int(seed)}.mp4"
            animate_background(info["path"], clip, seconds=float(seconds),
                               width=int(width), height=int(height))
            result["video"] = str(clip)
        return result

    def cards(
        self,
        project_id: str,
        boundaries: list[dict[str, Any]],
        *,
        palette: str = "",
        width: int = 1080,
        height: int = 1920,
    ) -> list[dict[str, Any]]:
        """Render timed section cards for a scripted narration's boundaries."""
        project_dir = Path(self.projects.get(project_id).root)
        return make_cards(boundaries, project_dir / "renders" / "cards",
                          palette=palette, width=int(width), height=int(height))

    def compile(self, project_id: str, paths: list[str], *, out_name: str = "compilation.mp4") -> dict[str, Any]:
        if not paths:
            raise ValidationError("nothing to compile")
        project_dir = Path(self.projects.get(project_id).root)
        report = concat_shorts(paths, project_dir / "renders" / out_name)
        return report
