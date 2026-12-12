"""Procedural, palette-linked video backgrounds.

Recipes (all deterministic for a given seed):

- ``gradient``: vertical palette gradient with soft radial glows, fine grain
  and a gentle vignette.
- ``shapes``: the gradient plus translucent circles, arcs and a wave line —
  designed to sit behind a centred character without fighting the captions.
- ``photo``: a user-supplied image, cover-cropped, blurred and darkened at
  the caption band so text stays readable.

``animate_background`` turns a still into a slow-drifting clip (gentle
horizontal pan over an oversized frame) so exports feel alive without the
cost of per-frame generation.
"""

from __future__ import annotations

import math
import random
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from .core.media import ffmpeg_path
from .errors import ValidationError
from .theming import get_palette

RECIPES = ("gradient", "shapes", "photo")


def _gradient_array(palette: dict[str, Any], width: int, height: int) -> np.ndarray:
    top = np.array(palette["top_rgb"], dtype=np.float32)
    bottom = np.array(palette["bottom_rgb"], dtype=np.float32)
    t = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None, None]
    column = top[None, None, :] * (1.0 - t) + bottom[None, None, :] * t
    return np.repeat(column, int(width), axis=1).copy()


def _add_glows(array: np.ndarray, palette: dict[str, Any], rng: random.Random) -> np.ndarray:
    height, width = array.shape[:2]
    glow_color = np.array(palette["glow_rgb"], dtype=np.float32)
    accent = np.array(palette["accent_rgb"], dtype=np.float32)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    out = array.copy()
    for color, strength, cx_f, cy_f, r_f in (
        (glow_color, 0.55, 0.78, 0.18, 0.55),
        (accent, 0.35, 0.12, 0.62, 0.45),
    ):
        cx, cy = width * cx_f, height * cy_f
        radius = width * r_f
        falloff = np.exp(-(((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * radius ** 2)))
        out += (color - out) * (falloff[..., None] * strength)
    return out


def _finish(array: np.ndarray, rng: random.Random) -> Image.Image:
    height, width = array.shape[:2]
    # Gentle vignette.
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    dx = (xx - width / 2.0) / (width / 2.0)
    dy = (yy - height / 2.0) / (height / 2.0)
    vignette = 1.0 - 0.16 * np.clip(dx ** 2 + dy ** 2 - 0.55, 0.0, 1.0)
    array = array * vignette[..., None]
    # Fine deterministic grain avoids banding in gradients.
    noise = np.random.default_rng(rng.randrange(1 << 30)).normal(
        0.0, 3.0, array.shape[:2])[..., None]
    array = np.clip(array + noise, 0, 255)
    return Image.fromarray(array.astype(np.uint8), mode="RGB")


def _gradient_image(palette: dict[str, Any], width: int, height: int,
                    seed: int) -> Image.Image:
    rng = random.Random(seed)
    array = _add_glows(_gradient_array(palette, width, height), palette, rng)
    return _finish(array, rng)


def _shapes_image(palette: dict[str, Any], width: int, height: int, seed: int) -> Image.Image:
    rng = random.Random(seed)
    base = _gradient_image(palette, width, height, seed).convert("RGBA")
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    accent = tuple(palette["accent_rgb"])  # type: ignore[arg-type]
    glow = tuple(palette["glow_rgb"])  # type: ignore[arg-type]
    for _ in range(7):
        cx, cy = rng.uniform(0, width), rng.uniform(0, height)
        r = rng.uniform(width * 0.06, width * 0.20)
        color = accent if rng.random() < 0.5 else glow
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color + (70,), width=6)
    # One calm wave across the lower third, behind the character's feet.
    points = []
    base_y = height * 0.78
    for x in range(0, width + 1, 24):
        y = base_y + math.sin(x / width * math.pi * 2 + seed) * height * 0.02
        points.append((x, y))
    draw.line(points, fill=glow + (90,), width=8)
    return Image.alpha_composite(base, overlay).convert("RGB")


def _photo_image(source: Path, palette: dict[str, Any], width: int, height: int) -> Image.Image:
    with Image.open(source) as image:
        photo = image.convert("RGB")
    scale = max(width / photo.width, height / photo.height)
    resized = photo.resize((round(photo.width * scale), round(photo.height * scale)),
                           Image.Resampling.LANCZOS)
    x = (resized.width - width) // 2
    y = (resized.height - height) // 2
    cropped = resized.crop((x, y, x + width, y + height))
    blurred = cropped.filter(ImageFilter.GaussianBlur(radius=max(6, width // 90)))
    blurred = ImageEnhance.Color(blurred).enhance(0.9)
    # Darken the caption band (bottom ~22%) for readable burnt captions and
    # the top strip behind the title, regardless of the photo.
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    dark = tuple(palette["panel"][:3])  # type: ignore[arg-type]
    for row in range(int(height * 0.74), height):
        alpha = int(120 * (row - height * 0.74) / max(1.0, height * 0.26))
        odraw.line([(0, row), (width, row)], fill=dark + (alpha,))
    for row in range(int(height * 0.16)):
        alpha = int(90 * (1.0 - row / max(1.0, height * 0.16)))
        odraw.line([(0, row), (width, row)], fill=dark + (alpha,))
    return Image.alpha_composite(blurred.convert("RGBA"), overlay).convert("RGB")


def generate_background(
    out_path: Path | str,
    *,
    palette: str = "",
    recipe: str = "gradient",
    seed: int = 7,
    width: int = 1080,
    height: int = 1920,
    source: Path | str = "",
) -> dict[str, Any]:
    """Generate one background still and return its provenance dict."""
    recipe = (recipe or "gradient").strip().lower()
    if recipe not in RECIPES:
        raise ValidationError(f"unknown background recipe {recipe!r}; choose from {RECIPES}")
    tokens = get_palette(palette)
    if recipe == "photo":
        src = Path(source)
        if not src.is_file():
            raise ValidationError(f"photo background source not found: {src}")
        image = _photo_image(src, tokens, width, height)
    elif recipe == "shapes":
        image = _shapes_image(tokens, width, height, int(seed))
    else:
        image = _gradient_image(tokens, width, height, int(seed))
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target)
    return {
        "path": str(target),
        "palette": tokens["name"],
        "recipe": recipe,
        "seed": int(seed),
        "width": int(width),
        "height": int(height),
        "source": str(source or ""),
    }


def animate_background(
    still_path: Path | str,
    out_path: Path | str,
    *,
    seconds: float,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
) -> Path:
    """Turn a still into a slow-panning clip with a silent audio track."""
    still = Path(still_path)
    if not still.is_file():
        raise FileNotFoundError(f"background still not found: {still}")
    if seconds <= 0:
        raise ValidationError("animated background needs a positive duration")
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    over_w, over_h = int(width * 1.18), int(height * 1.18)
    pan = f"(in_w-{width})*t/{float(seconds):.3f}"
    vf = (
        f"scale={over_w}:{over_h}:flags=lanczos,"
        f"crop={width}:{height}:'{pan}':{(over_h - height) // 2},fps={fps},format=yuv420p"
    )
    cmd = [
        ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
        "-loop", "1", "-framerate", str(fps), "-i", str(still),
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-vf", vf, "-t", f"{float(seconds):.3f}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26",
        "-c:a", "aac", "-b:a", "96k", "-shortest", str(target),
    ]
    subprocess.run(cmd, check=True, timeout=900)
    return target
