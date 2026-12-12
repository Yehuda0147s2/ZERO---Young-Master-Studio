"""Thumbnail Studio — deterministic title cards built with Pillow."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from ..errors import ValidationError
from .base import Studio

BRAND = "ZERO — YOUNG MASTER 3D STUDIO"
CREDIT = "Created under YoungKush Studio M.A."

FONT_CANDIDATES = [
    "C:/Windows/Fonts/impact.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/seguisb.ttf",
]


def _font(size: int) -> ImageFont.FreeTypeFont:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                continue
    return ImageFont.load_default(size=size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if draw.textlength(trial, font=font) <= width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines[:3]


class ThumbnailStudio(Studio):
    def __init__(self, projects: Any) -> None:
        super().__init__(
            id="thumbnail",
            title="Thumbnail Studio",
            description="Creates branded vertical thumbnails with typography and an accent frame.",
            capabilities=("title_card", "thumbnail"),
            tools=("Pillow", "system fonts"),
            notes="Rendered locally; no stock imagery is downloaded.",
        )
        self.projects = projects

    def create(
        self,
        project_id: str,
        title: str,
        *,
        subtitle: str = "",
        accent: tuple[int, int, int] = (206, 44, 92),
        width: int = 1080,
        height: int = 1920,
        name: str = "thumbnail.png",
    ) -> dict[str, Any]:
        if not title.strip():
            raise ValidationError("a thumbnail title is required")
        project_dir = Path(self.projects.get(project_id).root)
        target = project_dir / "renders" / name
        target.parent.mkdir(parents=True, exist_ok=True)

        image = Image.new("RGB", (width, height), (14, 13, 20))
        draw = ImageDraw.Draw(image)
        for y in range(height):
            ratio = y / max(1, height - 1)
            shade = (
                int(14 + 26 * ratio),
                int(13 + 20 * ratio),
                int(20 + 40 * ratio),
            )
            draw.line([(0, y), (width, y)], fill=shade)

        # Accent geometry: a bold diagonal block and a hairline frame.
        draw.polygon(
            [(0, int(height * 0.52)), (width, int(height * 0.38)),
             (width, int(height * 0.52)), (0, int(height * 0.66))],
            fill=accent,
        )
        draw.rectangle([36, 36, width - 36, height - 36], outline=(240, 238, 246), width=4)

        title_font = _font(int(width * 0.115))
        lines = _wrap(draw, title.upper(), title_font, width - 180)
        y = int(height * 0.16)
        for line in lines:
            draw.text((90, y), line, font=title_font, fill=(250, 248, 255),
                      stroke_width=6, stroke_fill=(10, 9, 14))
            y += int(title_font.size * 1.06)

        if subtitle.strip():
            sub_font = _font(int(width * 0.052))
            draw.text((92, y + 26), subtitle.strip(), font=sub_font, fill=(250, 214, 120))

        brand_font = _font(int(width * 0.030))
        draw.text((90, height - 150), BRAND, font=brand_font, fill=(240, 238, 246))
        draw.text((90, height - 100), CREDIT, font=brand_font, fill=(160, 156, 172))
        image.save(target)
        return {"path": str(target), "size": [width, height]}
