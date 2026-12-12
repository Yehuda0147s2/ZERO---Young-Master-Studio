"""Architecture Studio — real geometry for spaces and buildings."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..scene3d import Scene, encode_frames, gallery_scene, render_scene_frames
from .base import Studio


class ArchitectureStudio(Studio):
    def __init__(self, projects: Any) -> None:
        super().__init__(
            id="architecture",
            title="Architecture Studio",
            description="Renders architectural scenes from a data description, with an orbiting camera.",
            capabilities=("build_scene", "orbit_render", "encode"),
            tools=("numpy software renderer", "FFmpeg"),
            notes="Every wall seen in the output exists in the scene file.",
        )
        self.projects = projects

    def build(
        self,
        project_id: str,
        spec: dict[str, Any] | None = None,
        *,
        frames: int = 48,
        width: int = 640,
        height: int = 360,
        encode: bool = False,
        fps: int = 24,
    ) -> dict[str, Any]:
        project_dir = Path(self.projects.get(project_id).root)
        scene = Scene.from_dict(spec) if spec else gallery_scene()
        if not scene.objects:
            scene = gallery_scene(scene.name)
        out_dir = project_dir / "renders" / "architecture"
        manifest = render_scene_frames(scene, out_dir, frames=frames, width=width, height=height)

        document = {
            "scene": scene.to_dict(),
            "frames": manifest["frames"],
            "size": [width, height],
            "triangles": manifest["triangles"],
            "frame_dir": str(out_dir),
        }
        self.projects.write_json(project_id, "architecture.json", document)

        video = None
        if encode:
            video = str(project_dir / "renders" / "architecture_orbit.mp4")
            encode_frames(manifest["frame_paths"], video, fps=fps)
            document["video"] = video
            self.projects.write_json(project_id, "architecture.json", document)

        return {
            **document,
            "preview": manifest["frame_paths"][0],
            "manifest": str(out_dir / "scene.json"),
        }
