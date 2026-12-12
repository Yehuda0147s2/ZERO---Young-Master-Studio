"""3D & Architecture Studio planning (Phase 12).

Read-only layer over ``zero.scene3d``: validates scene descriptions,
measures the built mesh (triangles), reports bounds/palette/emissive
objects and the default orbit camera, and plans a render (frames/size/fps
with duration and triangle-frame cost estimates) without rendering
anything. ``analyze_project`` audits the saved ``architecture.json`` from
Architecture Studio against the same rules. If a room appears in an
export, its geometry still has to exist in the scene file — this planner
checks the description, the renderer remains the proof.
"""

from __future__ import annotations

from typing import Any

from .errors import NotFound, ValidationError
from .scene3d import Scene, build_mesh, gallery_scene, scene_camera


def _is_vec3(value: Any) -> bool:
    return (isinstance(value, (list, tuple)) and len(value) == 3
            and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                    for v in value))


class ScenePlanner:
    """Scene description validation and render planning (read-only)."""

    def __init__(self, studio: Any = None) -> None:
        self.studio = studio

    # ------------------------------------------------------------------ describe
    def describe(self, spec: dict[str, Any] | None = None) -> dict[str, Any]:
        if spec is not None and not isinstance(spec, dict):
            raise ValidationError("scene spec must be a JSON object")
        problems: list[str] = []
        warnings: list[str] = []
        notes: list[str] = []
        try:
            scene = Scene.from_dict(spec) if spec else gallery_scene()
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"invalid scene spec: {exc}") from exc
        if not scene.objects:
            scene = gallery_scene(scene.name)
            notes.append("empty scene replaced by the deterministic Studio Gallery")
        # Validate explicitly requested dimensions even when the gallery
        # fallback above replaced an empty-object scene.
        requested = spec or {}
        for label in ("width", "depth", "height"):
            if label in requested:
                try:
                    value = float(requested[label])
                except (TypeError, ValueError):
                    problems.append(f"scene {label} must be a number")
                    continue
                if value <= 0:
                    problems.append(f"scene {label} must be positive (got {value})")
        for label, value in (("width", scene.width), ("depth", scene.depth),
                             ("height", scene.height)):
            if value <= 0:
                problems.append(f"scene {label} must be positive (got {value})")

        emissive = 0
        for index, entry in enumerate(scene.objects):
            if not isinstance(entry, dict):
                problems.append(f"object {index} is not an object")
                continue
            for field_name in ("center", "size", "color"):
                if not _is_vec3(entry.get(field_name)):
                    problems.append(
                        f"object {index} needs a numeric 3-vector {field_name!r}")
            size = entry.get("size")
            if _is_vec3(size) and any(float(v) <= 0 for v in size):
                problems.append(f"object {index} has a non-positive size")
            if float(entry.get("emissive") or 0.0) > 0:
                emissive += 1

        triangles = None
        if not problems:
            try:
                triangles = len(build_mesh(scene).triangles)
            except (KeyError, TypeError, ValueError) as exc:
                problems.append(f"scene does not build into a mesh: {exc}")
        camera = scene_camera(scene, 0.0)
        return {
            "scene": {
                "name": scene.name,
                "width": scene.width,
                "depth": scene.depth,
                "height": scene.height,
                "palette_keys": sorted(scene.palette),
                "object_count": len(scene.objects),
                "emissive_objects": emissive,
            },
            "triangles": triangles,
            "camera": {
                "eye": [round(v, 3) for v in camera.eye],
                "target": [round(v, 3) for v in camera.target],
                "fov": camera.fov,
            },
            "notes": notes,
            "problems": problems,
            "warnings": warnings,
            "ready": not problems,
        }

    # ------------------------------------------------------------------ render plan
    def plan_render(
        self,
        spec: dict[str, Any] | None = None,
        *,
        frames: int = 48,
        width: int = 640,
        height: int = 360,
        fps: int = 24,
    ) -> dict[str, Any]:
        for label, value, low, high in (
                ("frames", frames, 1, 900), ("width", width, 32, 2160),
                ("height", height, 32, 2160), ("fps", fps, 1, 120)):
            if isinstance(value, bool) or not isinstance(value, int) \
                    or not (low <= value <= high):
                raise ValidationError(f"{label} must be an integer in [{low}, {high}]")
        described = self.describe(spec)
        triangle_frames = (described["triangles"] or 0) * frames
        warnings = list(described["warnings"])
        if triangle_frames > 200_000:
            warnings.append(
                f"render cost is high ({triangle_frames} triangle-frames); "
                "expect a slow orbit")
        return {
            **described,
            "warnings": warnings,
            "render": {
                "frames": frames,
                "width": width,
                "height": height,
                "fps": fps,
                "seconds": round(frames / fps, 3),
                "triangle_frames": triangle_frames,
                "preview_frame": "scene_0000.png",
                "video_name": "architecture_orbit.mp4",
            },
        }

    # ------------------------------------------------------------------ project audit
    def analyze_project(self, project_id: str) -> dict[str, Any]:
        if self.studio is None:
            raise ValidationError("analyze_project requires a studio")
        try:
            document = self.studio.projects.read_json(project_id, "architecture.json")
        except NotFound:
            raise
        described = self.describe(document.get("scene") or {})
        saved_triangles = document.get("triangles")
        problems = list(described["problems"])
        if saved_triangles is not None and described["triangles"] is not None \
                and int(saved_triangles) != described["triangles"]:
            problems.append(
                f"saved triangles ({saved_triangles}) differ from the scene "
                f"description ({described['triangles']})")
        return {
            **described,
            "project_id": project_id,
            "saved": {
                "frames": document.get("frames"),
                "size": document.get("size"),
                "triangles": saved_triangles,
                "has_video": bool(document.get("video")),
            },
            "problems": problems,
            "ready": not problems,
        }
