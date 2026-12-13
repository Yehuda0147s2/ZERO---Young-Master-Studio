"""Young Master character intelligence (Phase 8).

Read-only advisory layer over Character Studio / ``zero.character`` and the
compositor placement rules. It never renders and never changes a spec; it
reports what the current Young Master definition implies:

- palette, triangle count, and which quality preset the spec matches
  (``draft`` / ``final`` / ``custom``);
- motion profile classified from ``stride``/``bob``;
- default composite placement for a target frame and whether the sprite
  fits above the caption band;
- a deterministic pose plan for script roles (hook/lock-in/body/rehook/
  closing/cta) — staging suggestions only, no invented content;
- suggestions/warnings and a ``ready`` verdict.

The compliance rule stays where it belongs: exported presence is proven by
the compositor validator, not by this analysis.
"""

from __future__ import annotations

from typing import Any

from .character import (
    QUALITY_PRESETS,
    SPRITE_FRAMES,
    SPRITE_HEIGHT,
    SPRITE_WIDTH,
    CharacterSpec,
    default_camera,
    triangle_count,
)
from .compositor import default_region
from .errors import ValidationError

ROLE_POSES: dict[str, dict[str, Any]] = {
    "hook": {"phase": 0.0, "suggestion": "open on the neutral stance, character centred"},
    "lockin": {"phase": 0.25, "suggestion": "begin the walk cycle as the promise lands"},
    "body": {"phase": None, "suggestion": "run the full cycle beneath the step cards"},
    "rehook": {"phase": 0.5, "suggestion": "mid-stride pass keeps energy up at the turn"},
    "closing": {"phase": 0.75, "suggestion": "settle toward neutral as the summary lands"},
    "cta": {"phase": 1.0, "suggestion": "return to neutral stance for the call to action"},
}
_DEFAULT_ROLE_POSE = {"phase": None, "suggestion": "run the standard cycle"}


def _stride_class(stride: float) -> str:
    if stride <= 0:
        return "static"
    if stride < 0.25:
        return "gentle"
    if stride <= 0.5:
        return "standard"
    return "energetic"


def _bob_class(bob: float) -> str:
    if bob <= 0:
        return "flat"
    if bob < 0.015:
        return "subtle"
    if bob <= 0.035:
        return "standard"
    return "bouncy"


def _preset_name(spec: CharacterSpec) -> str:
    current = {
        "supersample": spec.supersample,
        "smooth_shading": spec.smooth_shading,
        "specular": spec.specular,
        "rim_light": spec.rim_light,
        "contact_shadow": spec.contact_shadow,
        "specular_power": getattr(spec, "specular_power", 24.0),
        "rim_color": tuple(getattr(spec, "rim_color", (120, 130, 150))),
        "wear": getattr(spec, "wear", 0.0),
    }
    # Presets are sparse (draft/final predate the style fields), so
    # compare against preset-over-defaults rather than the raw dict;
    # otherwise a styled spec could spuriously match "final" first.
    defaults = CharacterSpec().to_dict()
    for name, preset in QUALITY_PRESETS.items():
        effective = {**defaults, **preset}
        if all(current.get(key) == effective.get(key) for key in current):
            return name
    return "custom"


def _role_name(item: Any) -> str:
    if isinstance(item, dict):
        return str(item.get("role") or "").strip().lower()
    return str(item or "").strip().lower()


class CharacterIntelligence:
    """Analyses the Young Master definition on top of a ZeroStudio."""

    def __init__(self, studio: Any) -> None:
        self.studio = studio

    def analyze(
        self,
        project_id: str | None = None,
        *,
        roles: list[Any] | None = None,
        width: int = 1080,
        height: int = 1920,
    ) -> dict[str, Any]:
        if width < 64 or height < 64:
            raise ValidationError("width and height must be at least 64")
        studio = self.studio
        char_studio = studio.studios.get("character")
        defined = False
        if project_id:
            spec = char_studio.load_spec(project_id)  # NotFound propagates
            try:
                studio.projects.read_json(project_id, "character.json")
                defined = True
            except Exception:
                defined = False
        else:
            spec = CharacterSpec()

        problems: list[str] = []
        suggestions: list[dict[str, str]] = []

        def warn(area: str, message: str) -> None:
            suggestions.append({"area": area, "level": "warning", "message": message})

        def info(area: str, message: str) -> None:
            suggestions.append({"area": area, "level": "info", "message": message})

        if not defined:
            info("spec", "no project character.json; built-in Young Master defaults analysed")
        preset = _preset_name(spec)
        if preset == "draft":
            warn("quality", "spec matches the draft preset; use final quality for deliverables")
        elif preset == "custom":
            info("quality", "spec matches neither preset; export rendering uses the spec as-is")
        if spec.stride <= 0:
            warn("motion", "stride is zero: the pose sheet will look frozen")
        if spec.bob > 0.06:
            warn("motion", "bob is very high; expect an exaggerated bounce at 30 fps")

        x, y, w, h = default_region(width, height, (SPRITE_WIDTH, SPRITE_HEIGHT))
        fits = x + w <= width and y + h <= height
        caption_safe = y + h <= round(height * 0.92)
        if not fits:
            problems.append(
                f"sprite {SPRITE_WIDTH}x{SPRITE_HEIGHT} does not fit a {width}x{height} frame")
        if not caption_safe:
            warn("placement", "default region approaches the caption band at this frame size")

        camera = default_camera()
        pose_plan = []
        for item in roles or []:
            role = _role_name(item)
            pose = ROLE_POSES.get(role, _DEFAULT_ROLE_POSE)
            pose_plan.append({
                "role": role or "body",
                "phase": pose["phase"],
                "suggestion": pose["suggestion"],
            })

        return {
            "brand": "Young Master",
            "project_id": project_id,
            "defined": defined,
            "spec": {
                "name": spec.name,
                "palette": spec.palette(),
                "colors": {
                    key: "#%02x%02x%02x" % tuple(getattr(spec, key))
                    for key in ("skin", "hair", "jacket", "pants", "shoes",
                                "trim", "shirt", "accent", "eye")
                },
                "stride": spec.stride,
                "bob": spec.bob,
            },
            "triangles": triangle_count(spec),
            "quality": {"preset": preset},
            "sprite": {"size": [SPRITE_WIDTH, SPRITE_HEIGHT], "frames": SPRITE_FRAMES},
            "placement": {
                "frame": [width, height],
                "region": {"x": x, "y": y, "width": w, "height": h},
                "fits": fits,
                "caption_safe": caption_safe,
            },
            "camera": {
                "eye": list(camera.eye),
                "target": list(camera.target),
                "fov": camera.fov,
            },
            "motion": {
                "stride_class": _stride_class(spec.stride),
                "bob_class": _bob_class(spec.bob),
            },
            "pose_plan": pose_plan,
            "suggestions": suggestions,
            "problems": problems,
            "ready": not problems,
        }
