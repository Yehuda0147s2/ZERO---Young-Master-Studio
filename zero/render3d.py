"""A small, dependency-free software 3D renderer.

Why this exists: no 3D package (Blender, trimesh, pyrender) is installed on this
machine. Instead of faking 3D with flat images, ZERO ships a compact rasteriser
that turns triangle meshes into RGBA PNG frames using only ``numpy`` and
``Pillow``. It is deliberately simple — flat shading, a directional light, a
z-buffer and a silhouette outline — but everything it draws is real geometry
projected through a real perspective camera.

Used by the Character Studio (animated humanoid) and the Architecture Studio
(rooms, buildings, props).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np
from PIL import Image

Vec3 = np.ndarray
Color = tuple[int, int, int]


def vec(x: float, y: float, z: float) -> Vec3:
    return np.array([x, y, z], dtype=np.float64)


def normalize(v: Vec3) -> Vec3:
    length = float(np.linalg.norm(v))
    return v / length if length > 1e-9 else v


def rotation_x(angle: float) -> np.ndarray:
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], dtype=np.float64)


def rotation_y(angle: float) -> np.ndarray:
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=np.float64)


@dataclass
class Triangle:
    """One flat-shaded triangle in world space."""

    a: Vec3
    b: Vec3
    c: Vec3
    color: Color
    emissive: float = 0.0

    def vertices(self) -> Vec3:
        return np.stack([self.a, self.b, self.c])

    def normal(self) -> Vec3:
        ux = self.b[0] - self.a[0]
        uy = self.b[1] - self.a[1]
        uz = self.b[2] - self.a[2]
        vx = self.c[0] - self.a[0]
        vy = self.c[1] - self.a[1]
        vz = self.c[2] - self.a[2]
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
        return np.array([nx / length, ny / length, nz / length], dtype=np.float64)


@dataclass
class Mesh:
    """A bag of triangles plus cheap transform helpers."""

    triangles: list[Triangle] = field(default_factory=list)

    def extend(self, other: "Mesh") -> "Mesh":
        self.triangles.extend(other.triangles)
        return self

    def translate(self, offset: Sequence[float]) -> "Mesh":
        shift = np.asarray(offset, dtype=np.float64)
        for tri in self.triangles:
            tri.a = tri.a + shift
            tri.b = tri.b + shift
            tri.c = tri.c + shift
        return self

    def rotate(self, matrix: np.ndarray, pivot: Sequence[float] = (0, 0, 0)) -> "Mesh":
        origin = np.asarray(pivot, dtype=np.float64)
        for tri in self.triangles:
            tri.a = matrix @ (tri.a - origin) + origin
            tri.b = matrix @ (tri.b - origin) + origin
            tri.c = matrix @ (tri.c - origin) + origin
        return self

    def bounds(self) -> tuple[Vec3, Vec3]:
        points = np.concatenate([t.vertices() for t in self.triangles], axis=0)
        return points.min(axis=0), points.max(axis=0)


def box(
    center: Sequence[float],
    size: Sequence[float],
    color: Color,
    *,
    emissive: float = 0.0,
    rotation: np.ndarray | None = None,
) -> Mesh:
    """Axis-aligned (or pre-rotated) box built from 12 triangles."""
    cx, cy, cz = (float(v) for v in center)
    sx, sy, sz = (float(v) / 2.0 for v in size)
    corners = [
        (cx - sx, cy - sy, cz - sz), (cx + sx, cy - sy, cz - sz),
        (cx + sx, cy + sy, cz - sz), (cx - sx, cy + sy, cz - sz),
        (cx - sx, cy - sy, cz + sz), (cx + sx, cy - sy, cz + sz),
        (cx + sx, cy + sy, cz + sz), (cx - sx, cy + sy, cz + sz),
    ]
    points = [np.array(c, dtype=np.float64) for c in corners]
    if rotation is not None:
        center_vec = np.array([cx, cy, cz], dtype=np.float64)
        points = [rotation @ (p - center_vec) + center_vec for p in points]
    faces = [
        (0, 1, 2), (0, 2, 3),  # back (-z)
        (4, 6, 5), (4, 7, 6),  # front (+z)
        (0, 4, 5), (0, 5, 1),  # bottom (-y)
        (3, 2, 6), (3, 6, 7),  # top (+y)
        (0, 3, 7), (0, 7, 4),  # left (-x)
        (1, 5, 6), (1, 6, 2),  # right (+x)
    ]
    mesh = Mesh()
    for i, j, k in faces:
        mesh.triangles.append(Triangle(points[i], points[j], points[k], color, emissive))
    return mesh


def hinged_limb(
    pivot: Sequence[float],
    size: Sequence[float],
    color: Color,
    *,
    angle: float = 0.0,
    axis: str = "x",
    emissive: float = 0.0,
) -> Mesh:
    """A box hanging below ``pivot``, rotated about that pivot (walk cycle)."""
    px, py, pz = (float(v) for v in pivot)
    sx, sy, sz = (float(v) for v in size)
    mesh = box((px, py - sy / 2.0, pz), (sx, sy, sz), color, emissive=emissive)
    matrix = rotation_x(angle) if axis == "x" else rotation_y(angle)
    return mesh.rotate(matrix, pivot=(px, py, pz))


@dataclass
class Camera:
    """Perspective camera looking from ``eye`` at ``target``."""

    eye: tuple[float, float, float] = (0.0, 1.15, 4.4)
    target: tuple[float, float, float] = (0.0, 0.95, 0.0)
    up: tuple[float, float, float] = (0.0, 1.0, 0.0)
    fov: float = 38.0

    def basis(self) -> tuple[Vec3, Vec3, Vec3]:
        eye = vec(*self.eye)
        forward = normalize(vec(*self.target) - eye)
        right = normalize(np.cross(forward, vec(*self.up)))
        up = np.cross(right, forward)
        return eye, right, up


class Renderer:
    """Rasterises a mesh to an RGBA array and can save it as PNG."""

    def __init__(
        self,
        width: int,
        height: int,
        camera: Camera | None = None,
        *,
        background: tuple[int, int, int, int] = (0, 0, 0, 0),
        light: tuple[float, float, float] = (-0.45, 0.85, 0.55),
        ambient: float = 0.38,
        outline: int = 3,
        outline_color: tuple[int, int, int] = (18, 16, 24),
        smooth: bool = False,
        specular: float = 0.0,
        rim: float = 0.0,
        fill: float = 0.0,
        specular_power: float = 24.0,
        rim_color: tuple[int, int, int] = (120, 130, 150),
        wear: float = 0.0,
        supersample: int = 1,
        contact_shadow: bool = False,
    ) -> None:
        self.width = int(width)
        self.height = int(height)
        self.camera = camera or Camera()
        self.background = background
        self.light = normalize(vec(*light))
        self.ambient = ambient
        self.outline = outline
        self.outline_color = outline_color
        # Quality upgrades (opt-in; defaults preserve the original flat look):
        # smooth per-vertex normals, Blinn-Phong specular, fresnel rim light,
        # a fill light, supersampling anti-aliasing and a soft contact shadow.
        # Style-finish params (specular power / rim tint / per-part wear)
        # also default to the original look, so existing renders stay
        # byte-identical unless a style preset opts in.
        if float(specular_power) <= 0:
            raise ValueError("specular_power must be greater than zero")
        if not (0.0 <= float(wear) <= 1.0):
            raise ValueError("wear must be between 0 and 1")
        rim_values = tuple(int(v) for v in rim_color)
        if len(rim_values) != 3:
            raise ValueError("rim_color must have exactly three components")
        self.smooth = smooth
        self.specular = float(specular)
        self.rim = float(rim)
        self.fill = float(fill)
        self.specular_power = float(specular_power)
        self.rim_color: tuple[int, int, int] = rim_values  # type: ignore[assignment]
        self.wear = float(wear)
        self.fill_light = normalize(vec(0.65, 0.25, 0.45))
        self.supersample = max(1, int(supersample))
        self.contact_shadow = contact_shadow

    # ------------------------------------------------------------------ render
    def render(self, mesh: Mesh | Iterable[Triangle]) -> np.ndarray:
        triangles = mesh.triangles if isinstance(mesh, Mesh) else list(mesh)
        if self.supersample > 1:
            ss = self.supersample
            sub = Renderer(
                self.width * ss, self.height * ss, self.camera,
                background=self.background, light=tuple(self.light), ambient=self.ambient,
                outline=self.outline * ss, outline_color=self.outline_color,
                smooth=self.smooth, specular=self.specular, rim=self.rim,
                fill=self.fill, specular_power=self.specular_power,
                rim_color=self.rim_color, wear=self.wear,
                supersample=1, contact_shadow=False,
            )
            # Recover the un-normalised light direction for the sub-renderer.
            sub.light = self.light
            hi = sub.render(triangles)
            image = Image.fromarray(hi, mode="RGBA").resize(
                (self.width, self.height), Image.Resampling.BOX)
            rgba = np.asarray(image, dtype=np.uint8).copy()
            if self.contact_shadow:
                rgba = self._add_contact_shadow(rgba)
            return rgba
        vertex_normals = self._vertex_normals(triangles) if self.smooth else None
        w, h = self.width, self.height
        color = np.zeros((h, w, 3), dtype=np.float32)
        color[:, :] = self.background[:3]
        alpha = np.zeros((h, w), dtype=np.float32)
        alpha[:, :] = self.background[3] / 255.0
        depth = np.full((h, w), np.inf, dtype=np.float64)

        eye, right, up = self.camera.basis()
        forward = normalize(vec(*self.camera.target) - eye)
        focal = (h / 2.0) / np.tan(np.radians(self.camera.fov) / 2.0)
        cx, cy = w / 2.0, h / 2.0

        if not self.smooth and triangles:
            # Vectorised flat-shading pre-pass (Phase 15): normals, back-face
            # culling, camera-space projection and per-face shade for every
            # triangle in a few array ops instead of dozens of tiny ones.
            # The rasteriser, triangle order and shading maths are unchanged;
            # only the per-triangle bookkeeping is batched.
            verts_all = np.stack([tri.vertices() for tri in triangles])
            normals = np.cross(verts_all[:, 1] - verts_all[:, 0],
                               verts_all[:, 2] - verts_all[:, 0])
            lengths = np.linalg.norm(normals, axis=1)
            normals = np.divide(
                normals, lengths[:, None],
                out=np.zeros_like(normals), where=lengths[:, None] > 0)
            centroids = verts_all.mean(axis=1)
            facing = np.einsum("ij,ij->i", normals, eye - centroids) > 0.0
            local_all = verts_all - eye
            cam_x = np.einsum("nvi,i->nv", local_all, right)
            cam_y = np.einsum("nvi,i->nv", local_all, up)
            cam_z = np.einsum("nvi,i->nv", local_all, forward)
            valid = facing & np.all(cam_z > 0.05, axis=1)
            colors = np.asarray([tri.color for tri in triangles], dtype=np.float64)
            emissive = np.asarray([float(tri.emissive) for tri in triangles])
            diffuse = np.clip(normals @ self.light, 0.0, None)
            shade = self.ambient + (1.0 - self.ambient) * diffuse
            factors = np.where(emissive > 0, emissive, shade)
            rgb_faces = np.clip(colors * factors[:, None], 0, 255)
            for i in np.nonzero(valid)[0]:
                sx = cx + focal * cam_x[i] / cam_z[i]
                sy = cy - focal * cam_y[i] / cam_z[i]
                self._raster(color, alpha, depth, np.stack([sx, sy], axis=1),
                             cam_z[i], np.tile(rgb_faces[i], (3, 1)))
        else:
            for tri_index, tri in enumerate(triangles):
                verts = tri.vertices()
                normal = tri.normal()
                # Back-face culling: all shapes here are closed, so this is safe and
                # roughly halves the rasterisation work.
                centroid = verts.sum(axis=0) / 3.0
                if float(np.dot(normal, eye - centroid)) <= 0.0:
                    continue
                if tri.emissive > 0:
                    rgb_v = np.tile(np.array(tri.color, dtype=np.float64) * tri.emissive, (3, 1))
                    rgb_v = np.clip(rgb_v, 0, 255)
                elif self.smooth and vertex_normals is not None:
                    rgb_v = np.stack([
                        self._shade_vertex(
                            tri, vertex, vertex_normals, eye, part_index=tri_index)
                        for vertex in verts
                    ])
                else:
                    shade = self.ambient + (1.0 - self.ambient) * max(
                        0.0, float(np.dot(normal, self.light)))
                    rgb_v = np.tile(
                        np.clip(np.array(tri.color, dtype=np.float64) * shade, 0, 255), (3, 1))
                local = verts - eye
                cam = np.stack([local @ right, local @ up, local @ forward], axis=1)
                if np.any(cam[:, 2] <= 0.05):
                    continue
                sx = cx + focal * cam[:, 0] / cam[:, 2]
                sy = cy - focal * cam[:, 1] / cam[:, 2]
                self._raster(color, alpha, depth, np.stack([sx, sy], axis=1), cam[:, 2], rgb_v)

        rgba = np.zeros((h, w, 4), dtype=np.uint8)
        rgba[..., :3] = np.clip(color, 0, 255).astype(np.uint8)
        rgba[..., 3] = np.clip(alpha * 255, 0, 255).astype(np.uint8)
        if self.outline > 0:
            rgba = self._apply_outline(rgba, self.outline)
        if self.contact_shadow:
            rgba = self._add_contact_shadow(rgba)
        return rgba

    # ------------------------------------------------------------------ shading
    @staticmethod
    def _vertex_normals(triangles: list[Triangle]) -> dict[tuple[float, float, float], Vec3]:
        """Smooth normals: average face normals at identical vertex positions."""
        accum: dict[tuple[float, float, float], Vec3] = {}
        for tri in triangles:
            n = tri.normal()
            for vertex in tri.vertices():
                key = (round(float(vertex[0]), 4), round(float(vertex[1]), 4),
                       round(float(vertex[2]), 4))
                accum[key] = accum.get(key, np.zeros(3)) + n
        return {key: normalize(total) for key, total in accum.items()}

    def _shade_vertex(
        self, tri: Triangle, vertex: Vec3,
        vertex_normals: dict[tuple[float, float, float], Vec3], eye: Vec3,
        part_index: int = 0,
    ) -> Vec3:
        key = (round(float(vertex[0]), 4), round(float(vertex[1]), 4),
               round(float(vertex[2]), 4))
        normal = vertex_normals.get(key, tri.normal())
        base = np.array(tri.color, dtype=np.float64)
        diff = max(0.0, float(np.dot(normal, self.light)))
        fill = self.fill * max(0.0, float(np.dot(normal, self.fill_light)))
        shade = self.ambient + (1.0 - self.ambient) * diff + fill
        # Per-part finish variation (the wet-enamel example's part-number
        # analogue in cpp-3d-styles): a stable integer hash of the triangle
        # index modulates tone/specular so wear stays attached to the part
        # instead of swimming in screen space. wear=0 skips this entirely
        # and reproduces the original shading exactly.
        variation = 0.0
        if self.wear > 0:
            mixed = ((int(part_index) + 1) * 2654435761) & 0xFFFFFFFF
            mixed ^= mixed >> 15
            mixed = (mixed * 2246822519) & 0xFFFFFFFF
            mixed ^= mixed >> 13
            variation = (mixed / 0xFFFFFFFF) * 2.0 - 1.0
        rgb = base * shade * (1.0 + self.wear * 0.12 * variation)
        view = normalize(eye - vertex)
        if self.specular > 0:
            half = normalize(self.light + view)
            strength = self.specular * max(
                0.0, 1.0 + self.wear * 0.7 * variation)
            spec = strength * (
                max(0.0, float(np.dot(normal, half))) ** self.specular_power)
            rgb = rgb + 200.0 * spec
        if self.rim > 0:
            fresnel = max(0.0, 1.0 - float(np.dot(normal, view))) ** 3
            rgb = rgb + (
                np.asarray(self.rim_color, dtype=np.float64) * self.rim * fresnel)
        return np.clip(rgb, 0, 255)

    def _add_contact_shadow(self, rgba: np.ndarray) -> np.ndarray:
        """Soft dark ellipse under the feet (kept alpha ≤48 so the presence
        validator's >64 alpha mask is unaffected)."""
        h, w = rgba.shape[:2]
        cx, cy = w / 2.0, h * 0.965
        rx, ry = max(4.0, w * 0.30), max(3.0, h * 0.040)
        x0, x1 = int(max(0, cx - rx * 2)), int(min(w, cx + rx * 2 + 1))
        y0, y1 = int(max(0, cy - ry * 2)), int(min(h, cy + ry * 2 + 1))
        if x1 <= x0 or y1 <= y0:
            return rgba
        xs = (np.arange(x0, x1) - cx) / rx
        ys = (np.arange(y0, y1) - cy) / ry
        falloff = np.exp(-2.0 * (ys[:, None] ** 2 + xs[None, :] ** 2))
        shadow_alpha = (falloff * (48.0 / 255.0)).astype(np.float32)
        region = rgba[y0:y1, x0:x1].astype(np.float32)
        existing = region[..., 3:4] / 255.0
        new_alpha = np.maximum(existing, shadow_alpha[..., None])
        blend = shadow_alpha[..., None] * (1.0 - existing)
        region[..., :3] = np.where(
            blend > 0.001,
            (region[..., :3] * existing + np.array([10.0, 10.0, 14.0]) * blend)
            / np.maximum(new_alpha, 1e-6),
            region[..., :3],
        )
        region[..., 3:4] = new_alpha * 255.0
        rgba[y0:y1, x0:x1] = np.clip(region, 0, 255).astype(np.uint8)
        return rgba

    # ---------------------------------------------------------------- raster
    def _raster(
        self,
        color: np.ndarray,
        alpha: np.ndarray,
        depth: np.ndarray,
        screen: np.ndarray,
        z: np.ndarray,
        rgb: np.ndarray,
    ) -> None:
        h, w = color.shape[:2]
        x0 = max(int(np.floor(screen[:, 0].min())), 0)
        x1 = min(int(np.ceil(screen[:, 0].max())) + 1, w)
        y0 = max(int(np.floor(screen[:, 1].min())), 0)
        y1 = min(int(np.ceil(screen[:, 1].max())) + 1, h)
        if x1 <= x0 or y1 <= y0:
            return
        xs = np.arange(x0, x1, dtype=np.float64) + 0.5
        ys = np.arange(y0, y1, dtype=np.float64) + 0.5
        grid_x = xs[None, :]
        grid_y = ys[:, None]

        ax, ay = screen[0]
        bx, by = screen[1]
        cxp, cyp = screen[2]
        denominator = (by - cyp) * (ax - cxp) + (cxp - bx) * (ay - cyp)
        if abs(denominator) < 1e-9:
            return
        w0 = ((by - cyp) * (grid_x - cxp) + (cxp - bx) * (grid_y - cyp)) / denominator
        w1 = ((cyp - ay) * (grid_x - cxp) + (ax - cxp) * (grid_y - cyp)) / denominator
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -0.002) & (w1 >= -0.002) & (w2 >= -0.002)
        if not inside.any():
            return
        tri_depth = w0 * z[0] + w1 * z[1] + w2 * z[2]
        region_depth = depth[y0:y1, x0:x1]
        visible = inside & (tri_depth < region_depth)
        if not visible.any():
            return
        region_depth[visible] = tri_depth[visible]
        region_color = color[y0:y1, x0:x1]
        # Barycentric interpolation of per-vertex colours (smooth shading);
        # with flat shading all three vertex colours are identical, so the
        # interpolation collapses to that colour (weights sum to 1) — skip
        # the full-region blends entirely (Phase 15).
        if np.array_equal(rgb[0], rgb[1]) and np.array_equal(rgb[0], rgb[2]):
            region_color[visible] = rgb[0].astype(np.float32)
        else:
            interp = (w0[..., None] * rgb[0] + w1[..., None] * rgb[1]
                      + w2[..., None] * rgb[2]).astype(np.float32)
            region_color[visible] = interp[visible]
        region_alpha = alpha[y0:y1, x0:x1]
        region_alpha[visible] = 1.0

    def _apply_outline(self, rgba: np.ndarray, thickness: int) -> np.ndarray:
        mask = rgba[..., 3] > 16
        if not mask.any():
            return rgba
        eroded = mask.copy()
        for _ in range(max(1, thickness)):
            shifted = eroded.copy()
            shifted[1:, :] &= eroded[:-1, :]
            shifted[:-1, :] &= eroded[1:, :]
            shifted[:, 1:] &= eroded[:, :-1]
            shifted[:, :-1] &= eroded[:, 1:]
            eroded = shifted
        border = mask & ~eroded
        out = rgba.copy()
        out[border, 0] = self.outline_color[0]
        out[border, 1] = self.outline_color[1]
        out[border, 2] = self.outline_color[2]
        out[border, 3] = 255
        return out

    # ------------------------------------------------------------------ save
    def save(self, rgba: np.ndarray, path: Path | str) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(rgba, mode="RGBA").save(target)
        return target

    def render_to(self, mesh: Mesh | Iterable[Triangle], path: Path | str) -> Path:
        return self.save(self.render(mesh), path)


def coverage(rgba: np.ndarray) -> float:
    """Fraction of non-transparent pixels; a quick sanity metric."""
    return float((rgba[..., 3] > 16).mean())
