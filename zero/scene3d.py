"""Architecture / environment visualisation.

A scene is data — walls, floors, openings, furniture, emissive lights — and this
module turns it into a real 3D mesh, then an orbiting render. Nothing here is a
stock image; if a room appears in an exported video, the geometry exists.
"""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .core.media import extract_poster, ffmpeg_path, poster_timestamp, probe
from .render3d import Camera, Mesh, Renderer, box

X264_PRESETS = {"ultrafast", "superfast", "veryfast", "faster", "fast",
                "medium", "slow", "slower", "veryslow", "placebo"}

Color = tuple[int, int, int]

DEFAULT_PALETTE: dict[str, Color] = {
    "floor": (58, 54, 66),
    "wall": (222, 216, 206),
    "wall_back": (198, 192, 184),
    "trim": (52, 48, 60),
    "window": (120, 208, 246),
    "accent": (208, 46, 96),
    "furniture": (74, 86, 108),
    "light": (255, 232, 176),
}


@dataclass
class Scene:
    name: str = "Studio Gallery"
    width: float = 8.0
    depth: float = 9.0
    height: float = 3.4
    palette: dict[str, Color] = field(default_factory=lambda: dict(DEFAULT_PALETTE))
    objects: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "width": self.width,
            "depth": self.depth,
            "height": self.height,
            "palette": {k: list(v) for k, v in self.palette.items()},
            "objects": self.objects,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Scene":
        palette = dict(DEFAULT_PALETTE)
        for key, value in (data.get("palette") or {}).items():
            if isinstance(value, (list, tuple)) and len(value) == 3:
                palette[key] = tuple(int(v) for v in value)  # type: ignore[assignment]
        return cls(
            name=str(data.get("name") or "Studio Gallery"),
            width=float(data.get("width") or 8.0),
            depth=float(data.get("depth") or 9.0),
            height=float(data.get("height") or 3.4),
            palette=palette,
            objects=list(data.get("objects") or []),
        )


def gallery_scene(name: str = "Studio Gallery") -> Scene:
    """A deterministic, believable gallery interior used as the default."""
    scene = Scene(name=name)
    w, d, h = scene.width, scene.depth, scene.height
    c = scene.palette

    def add(center: tuple[float, float, float], size: tuple[float, float, float],
            color: Color, emissive: float = 0.0) -> None:
        scene.objects.append(
            {"center": list(center), "size": list(size), "color": list(color), "emissive": emissive}
        )

    add((0, -0.15, 0), (w, 0.3, d), c["floor"])            # floor slab
    add((0, h, 0), (w + 0.4, 0.25, d + 0.4), c["trim"])     # ceiling
    add((-w / 2, h / 2, 0), (0.25, h, d), c["wall"])         # left wall
    add((w / 2, h / 2, 0), (0.25, h, d), c["wall"])          # right wall
    add((0, h / 2, -d / 2), (w, h, 0.25), c["wall_back"])    # back wall

    # Window openings in the back wall, drawn as emissive panes.
    for offset in (-w / 4, w / 4):
        add((offset, h * 0.58, -d / 2 + 0.14), (w / 5, h * 0.42, 0.05), c["window"], 1.0)
        add((offset, h * 0.34, -d / 2 + 0.15), (w / 5 + 0.12, 0.06, 0.08), c["trim"])

    # Columns and a central plinth.
    for x in (-w / 3, w / 3):
        add((x, h / 2, -d / 2 + 1.1), (0.3, h, 0.3), c["trim"])
    add((0, 0.25, 0.4), (2.2, 0.5, 1.4), c["accent"])
    add((0, 0.62, 0.4), (1.9, 0.24, 1.1), c["light"], 0.45)

    # Seating and a low table.
    add((-2.4, 0.45, 2.2), (2.0, 0.5, 0.9), c["furniture"])
    add((-2.4, 0.78, 1.78), (2.0, 0.55, 0.22), c["furniture"])
    add((2.3, 0.3, 2.4), (1.1, 0.6, 1.1), c["trim"])
    add((2.3, 0.66, 2.4), (1.3, 0.08, 1.3), c["accent"], 0.5)

    # Ceiling light strips.
    for z in (-2.0, 0.6, 3.0):
        add((0, h - 0.18, z), (w * 0.7, 0.06, 0.18), c["light"], 0.9)
    return scene


def build_mesh(scene: Scene) -> Mesh:
    mesh = Mesh()
    for entry in scene.objects:
        center = tuple(float(v) for v in entry["center"])
        size = tuple(float(v) for v in entry["size"])
        color = tuple(int(v) for v in entry["color"])
        mesh.extend(
            box(center, size, color, emissive=float(entry.get("emissive", 0.0)))
        )
    return mesh


def scene_camera(scene: Scene, angle: float, radius: float = 9.4) -> Camera:
    centre = (0.0, 1.05, 0.0)
    eye = (
        centre[0] + radius * math.sin(angle),
        centre[1] + 3.1,
        centre[2] + radius * math.cos(angle),
    )
    return Camera(eye=eye, target=centre, fov=42.0)


def render_scene_frames(
    scene: Scene,
    out_dir: Path | str,
    *,
    frames: int = 72,
    width: int = 640,
    height: int = 360,
    turns: float = 1.0,
    radius: float = 9.4,
) -> dict[str, Any]:
    """Render an orbiting camera sequence and return a frame manifest."""
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    mesh = build_mesh(scene)
    paths: list[str] = []
    for index in range(max(1, frames)):
        angle = math.tau * turns * index / max(1, frames)
        renderer = Renderer(width, height, scene_camera(scene, angle, radius))
        path = target / f"scene_{index:04d}.png"
        renderer.render_to(mesh, path)
        paths.append(str(path))
    manifest = {
        "scene": scene.to_dict(),
        "frames": len(paths),
        "width": width,
        "height": height,
        "frame_paths": paths,
        "triangles": len(mesh.triangles),
    }
    (target / "scene.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def encode_frames(
    frame_paths: list[str],
    out_path: Path | str,
    *,
    fps: int = 30,
    # Deliverable-grade defaults, matching the ShortSpec upgrade (was CRF 20).
    crf: int = 18,
    preset: str = "medium",
) -> dict[str, Any]:
    """Encode a rendered PNG sequence into an MP4 (faststart + poster frame)."""
    if not frame_paths:
        raise ValueError("no frames to encode")
    if isinstance(crf, bool) or not isinstance(crf, int) or not (0 <= crf <= 51):
        raise ValueError("crf must be an integer between 0 and 51")
    if preset not in X264_PRESETS:
        raise ValueError(f"preset must be one of {sorted(X264_PRESETS)}")
    if isinstance(fps, bool) or not isinstance(fps, int) or not (1 <= fps <= 120):
        raise ValueError("fps must be an integer between 1 and 120")
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="zero-scene-") as tmp:
        work = Path(tmp)
        for index, source in enumerate(frame_paths):
            (work / f"frame_{index:05d}.png").write_bytes(Path(source).read_bytes())
        cmd = [
            ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
            "-framerate", str(fps), "-i", str(work / "frame_%05d.png"),
            "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if proc.returncode != 0:
            tail = (proc.stderr or "encode failed").strip().splitlines()[-1]
            raise RuntimeError(f"scene encode failed: {tail}")
    poster_path: str | None = None
    try:
        duration = float(probe(target)["duration"])
        poster = extract_poster(
            target, target.with_name(target.stem + ".poster.png"),
            timestamp=poster_timestamp(duration))
        poster_path = str(poster)
    except Exception:  # noqa: BLE001 - poster is decoration, video is the deliverable
        poster_path = None
    return {
        "output": str(target),
        "frames": len(frame_paths),
        "fps": fps,
        "crf": crf,
        "preset": preset,
        "poster_frame": poster_path,
    }
