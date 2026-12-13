"""The ZERO character: a real, renderable 3D humanoid.

No image assets and no external 3D package. The mesh is built from boxes,
posed by a deterministic function of time, and rasterised by
:mod:`zero.render3d`. Because the pose is a pure function, the quality centre
can regenerate the exact frame it expects and verify the character really made
it into the exported video.
"""

from __future__ import annotations

import json
import math
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from .render3d import Camera, Mesh, Renderer, Triangle, box, hinged_limb, rotation_x, rotation_y

Color = tuple[int, int, int]

SPRITE_WIDTH = 540
SPRITE_HEIGHT = 960
SPRITE_FRAMES = 30  # one second of a 30 fps walk/idle cycle


@dataclass
class CharacterSpec:
    """Everything that defines how the Young Master looks."""

    name: str = "Young Master"
    skin: Color = (228, 176, 138)
    hair: Color = (24, 20, 30)
    jacket: Color = (206, 44, 92)
    pants: Color = (34, 38, 56)
    shoes: Color = (16, 16, 22)
    trim: Color = (240, 198, 92)
    shirt: Color = (240, 238, 246)
    accent: Color = (58, 226, 208)
    eye: Color = (20, 18, 26)
    stride: float = 0.34
    bob: float = 0.022
    # Render-quality settings (see QUALITY_PRESETS). Defaults are the final
    # preset so every new pose sheet gets the upgraded look.
    supersample: int = 2
    smooth_shading: bool = True
    specular: float = 0.30
    rim_light: float = 0.35
    contact_shadow: bool = True
    # Style-finish settings (see QUALITY_PRESETS wet_night / wet_enamel).
    # Defaults reproduce the original final look exactly.
    specular_power: float = 24.0
    rim_color: Color = (120, 130, 150)
    wear: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CharacterSpec":
        known = {f for f in cls.__dataclass_fields__}
        values = {k: v for k, v in (data or {}).items() if k in known}
        # JSON round-trips turn colour tuples into lists; normalise so
        # equality (preset matching) and rendering stay stable.
        if "rim_color" in values and values["rim_color"] is not None:
            values["rim_color"] = tuple(int(v) for v in values["rim_color"])
        return cls(**values)

    def palette(self) -> list[str]:
        """Hex colours that belong to the character, for presence checks."""
        keys = ("skin", "hair", "jacket", "pants", "shoes", "trim", "shirt", "accent")
        return ["#%02x%02x%02x" % tuple(getattr(self, key)) for key in keys]


def sphere_ish(center: Sequence[float], size: float, color: Color) -> Mesh:
    """A cheap rounded head: a main box plus a slightly inset jaw box."""
    cx, cy, cz = center
    mesh = box((cx, cy, cz), (size, size, size), color)
    mesh.extend(box((cx, cy - size * 0.22, cz + size * 0.01), (size * 0.88, size * 0.42, size * 0.9), color))
    return mesh


def _end_of(pivot: Sequence[float], length: float, angle: float) -> tuple[float, float, float]:
    """Where a limb hanging from ``pivot`` ends after rotating by ``angle``."""
    px, py, pz = (float(v) for v in pivot)
    return (px, py - length * math.cos(angle), pz - length * math.sin(angle))


def build_character(spec: CharacterSpec, phase: float) -> Mesh:
    """Pose the character at ``phase`` in ``[0, 1)``.

    ``phase`` drives a gentle idle sway plus a walk cycle, so consecutive frames
    differ and the animation is visibly alive rather than a static sticker.
    """
    mesh = Mesh()
    turn = math.tau * phase
    bob = spec.bob * math.sin(turn * 2.0)
    swing = spec.stride * math.sin(turn)
    sway = 0.06 * math.sin(turn)

    # Torso and clothing -----------------------------------------------------
    mesh.extend(box((0.0, 1.18 + bob, 0.0), (0.44, 0.50, 0.26), spec.jacket))
    mesh.extend(box((0.0, 1.20 + bob, 0.142), (0.15, 0.42, 0.02), spec.shirt))
    mesh.extend(box((0.0, 1.44 + bob, 0.150), (0.30, 0.045, 0.025), spec.trim))
    mesh.extend(box((0.0, 1.06 + bob, 0.0), (0.46, 0.08, 0.28), spec.pants))
    mesh.extend(box((0.0, 1.24 + bob, -0.14), (0.30, 0.34, 0.02), spec.accent))

    # Neck and head ----------------------------------------------------------
    mesh.extend(box((0.0, 1.52 + bob, 0.0), (0.14, 0.10, 0.14), spec.skin))
    mesh.extend(sphere_ish((0.0, 1.68 + bob, 0.0), 0.30, spec.skin))
    mesh.extend(box((0.0, 1.81 + bob, -0.01), (0.33, 0.12, 0.31), spec.hair))
    mesh.extend(box((0.0, 1.68 + bob, -0.145), (0.32, 0.28, 0.05), spec.hair))
    mesh.extend(box((0.0, 1.775 + bob, 0.135), (0.30, 0.07, 0.04), spec.hair))
    # Gold circlet: the "Young Master" mark.
    mesh.extend(box((0.0, 1.855 + bob, 0.0), (0.305, 0.035, 0.29), spec.trim))
    # Eyes
    mesh.extend(box((-0.075, 1.695 + bob, 0.148), (0.055, 0.028, 0.012), spec.eye))
    mesh.extend(box((0.075, 1.695 + bob, 0.148), (0.055, 0.028, 0.012), spec.eye))

    # Arms -------------------------------------------------------------------
    for side, direction in ((-1.0, 1.0), (1.0, -1.0)):
        shoulder = (side * 0.285, 1.40 + bob, 0.0)
        upper_angle = swing * direction * 0.85 + sway
        mesh.extend(
            hinged_limb(shoulder, (0.12, 0.30, 0.14), spec.jacket, angle=upper_angle)
        )
        elbow = _end_of(shoulder, 0.30, upper_angle)
        fore_angle = upper_angle + 0.18 + 0.22 * (1.0 + direction * math.sin(turn))
        mesh.extend(
            hinged_limb(elbow, (0.11, 0.28, 0.13), spec.skin, angle=fore_angle)
        )
        wrist = _end_of(elbow, 0.28, fore_angle)
        mesh.extend(box(wrist, (0.13, 0.11, 0.14), spec.skin))

    # Legs -------------------------------------------------------------------
    for side, direction in ((-1.0, -1.0), (1.0, 1.0)):
        hip = (side * 0.115, 0.94 + bob, 0.0)
        leg_angle = swing * direction * 0.75
        mesh.extend(hinged_limb(hip, (0.155, 0.42, 0.17), spec.pants, angle=leg_angle))
        knee = _end_of(hip, 0.42, leg_angle)
        shin_angle = max(0.0, leg_angle * 0.55)
        mesh.extend(hinged_limb(knee, (0.145, 0.40, 0.16), spec.pants, angle=shin_angle))
        ankle = _end_of(knee, 0.40, shin_angle)
        mesh.extend(
            box((ankle[0], ankle[1] + 0.045, ankle[2] + 0.06), (0.16, 0.09, 0.28), spec.shoes)
        )

    # Whole-body sway about the feet keeps the silhouette from looking rigid.
    return mesh.rotate(rotation_y(sway), pivot=(0.0, 0.0, 0.0))


def default_camera() -> Camera:
    return Camera(eye=(0.0, 1.02, 4.15), target=(0.0, 0.95, 0.0), fov=34.0)


QUALITY_PRESETS: dict[str, dict[str, Any]] = {
    "draft": {"supersample": 1, "smooth_shading": False, "specular": 0.0,
              "rim_light": 0.0, "contact_shadow": False},
    "final": {"supersample": 2, "smooth_shading": True, "specular": 0.30,
              "rim_light": 0.35, "contact_shadow": True},
    # Style finishes adapted from the cpp-3d-styles Code-to-Video (C++)
    # skill: #503 "Wet streets at night" (long wet highlights, turquoise
    # rim against a warm key) and examples/wet-enamel (tight specular,
    # brass-tinted rim, stable per-part wear). Opt-in only: draft/final
    # above and the CharacterSpec defaults keep the original look, and
    # the presence validator regenerates poses with the same preset,
    # so styled exports still verify. See zero/render_backends.py.
    "wet_night": {"supersample": 2, "smooth_shading": True, "specular": 0.55,
                  "rim_light": 0.60, "contact_shadow": True,
                  "specular_power": 48.0, "rim_color": (56, 204, 242),
                  "wear": 0.35},
    "wet_enamel": {"supersample": 2, "smooth_shading": True, "specular": 0.45,
                   "rim_light": 0.45, "contact_shadow": True,
                   "specular_power": 64.0, "rim_color": (240, 198, 92),
                   "wear": 0.65},
}


def quality_spec(spec: CharacterSpec, quality: str = "final") -> CharacterSpec:
    """Return a copy of ``spec`` with a named quality preset applied."""
    preset = QUALITY_PRESETS.get(quality)
    if preset is None:
        choices = ", ".join(sorted(QUALITY_PRESETS))
        raise ValueError(f"unknown character quality {quality!r}; choose from: {choices}")
    data = {**spec.to_dict(), **preset}
    return CharacterSpec.from_dict(data)


def _renderer_for(spec: CharacterSpec, width: int, height: int) -> Renderer:
    return Renderer(
        width, height, default_camera(),
        smooth=spec.smooth_shading, specular=spec.specular, rim=spec.rim_light,
        fill=0.25, specular_power=getattr(spec, "specular_power", 24.0),
        rim_color=tuple(getattr(spec, "rim_color", (120, 130, 150))),
        wear=getattr(spec, "wear", 0.0),
        supersample=spec.supersample, contact_shadow=spec.contact_shadow,
    )


def render_pose(spec: CharacterSpec, frame: int, frames: int) -> np.ndarray:
    """Render frame ``frame`` of ``frames`` deterministically as RGBA."""
    renderer = _renderer_for(spec, SPRITE_WIDTH, SPRITE_HEIGHT)
    phase = (frame % max(1, frames)) / max(1, frames)
    return renderer.render(build_character(spec, phase))


def _render_worker(job: tuple[dict[str, Any], float, int, int, str]) -> str:
    """Process-pool worker: render one pose and write it to disk."""
    spec_data, phase, width, height, path = job
    spec = CharacterSpec.from_dict(spec_data)
    renderer = _renderer_for(spec, width, height)
    renderer.render_to(build_character(spec, phase), path)
    return path


def write_sprite_sheet(
    spec: CharacterSpec,
    out_dir: Path | str,
    *,
    frames: int = SPRITE_FRAMES,
    width: int = SPRITE_WIDTH,
    height: int = SPRITE_HEIGHT,
    workers: int | None = None,
) -> dict[str, Any]:
    """Render a pose sequence and write a manifest describing how to use it.

    Rendering happens in a process pool when more than one frame is requested;
    a single frame or an unavailable pool falls back to serial rendering.
    """
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    jobs = [
        (spec.to_dict(), index / frames, width, height, str(target / f"pose_{index:03d}.png"))
        for index in range(frames)
    ]
    started = time.perf_counter()
    pool_size = workers if workers is not None else min(max(1, (os.cpu_count() or 2)), 8)
    paths: list[str] = []
    if frames > 1 and pool_size > 1:
        try:
            from concurrent.futures import ProcessPoolExecutor

            with ProcessPoolExecutor(max_workers=min(pool_size, frames)) as pool:
                paths = list(pool.map(_render_worker, jobs))
        except (OSError, RuntimeError, ImportError):  # pragma: no cover - env specific
            paths = []
    if not paths:
        paths = [_render_worker(job) for job in jobs]
    elapsed = round(time.perf_counter() - started, 3)
    manifest = {
        "character": spec.to_dict(),
        "frames": frames,
        "width": width,
        "height": height,
        "camera": asdict(default_camera()),
        "frame_paths": paths,
        "palette": spec.palette(),
        "quality": {
            "supersample": spec.supersample,
            "smooth_shading": spec.smooth_shading,
            "specular": spec.specular,
            "rim_light": spec.rim_light,
            "contact_shadow": spec.contact_shadow,
        },
        "loop_seconds": round(frames / 30.0, 3),
        "render_seconds": elapsed,
    }
    (target / "character.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def load_spec(project_dir: Path | str, fallback: CharacterSpec | None = None) -> CharacterSpec:
    path = Path(project_dir) / "character.json"
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return CharacterSpec.from_dict(data.get("character") or data)
        except (ValueError, TypeError):
            pass
    return fallback or CharacterSpec()


def triangle_count(spec: CharacterSpec, phase: float = 0.0) -> int:
    return len(build_character(spec, phase).triangles)
