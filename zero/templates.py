"""Section-card templates rendered with Pillow.

Cards are transparent PNGs overlaid on the video for their section's time
window (hook / lock-in / rehooks / closing / CTA). Layouts are token-driven
from :mod:`zero.theming` so a palette change re-skins every card and the
background together. Text always comes from the user's script — templates
only arrange it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from .theming import get_palette

_FONT_CANDIDATES = {
    "display": ("C:/Windows/Fonts/impact.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    "body": ("C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/impact.ttf",
             "C:/Windows/Fonts/segoeuib.ttf"),
}


def load_font(kind: str, size: int) -> ImageFont.ImageFont:
    for candidate in _FONT_CANDIDATES.get(kind, ()):
        path = Path(candidate)
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    try:
        return ImageFont.load_default(size=size)  # type: ignore[call-arg]
    except TypeError:
        return ImageFont.load_default()


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: Any, max_width: int,
              max_lines: int = 4) -> list[str]:
    words = (text or "").split()
    if not words:
        return []
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if draw.textlength(trial, font=font) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
            if len(lines) >= max_lines:
                break
    if current and len(lines) < max_lines:
        lines.append(current)
    if len(lines) == max_lines and current and lines[-1] != current:
        lines[-1] = lines[-1].rstrip("…")[:]
    return lines[:max_lines]


def _draw_lines(draw: ImageDraw.ImageDraw, lines: list[str], x: int, y: int,
                font: Any, fill: tuple, line_height: int) -> int:
    for line in lines:
        draw.text((x, y), line, font=font, fill=fill)
        y += line_height
    return y


def render_card(
    kind: str,
    out_path: Path | str,
    *,
    palette: str = "",
    width: int = 1080,
    height: int = 1920,
    text: str = "",
    steps: list[str] | None = None,
    offer: str = "",
    keyword: str = "",
    url: str = "",
) -> Path:
    """Render one section card PNG (transparent, full-frame size)."""
    tokens = get_palette(palette)
    accent = tokens["accent_rgb"]  # type: ignore[assignment]
    text_rgb = tokens["text_rgb"]  # type: ignore[assignment]
    subtext = tokens["subtext_rgb"]  # type: ignore[assignment]
    panel = tokens["panel"]  # type: ignore[assignment]
    margin = int(width * 0.07)
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    if kind == "hook":
        bar_y = int(height * 0.09)
        draw.rounded_rectangle([margin, bar_y, margin + int(width * 0.18), bar_y + 18],
                               radius=9, fill=accent + (255,))
        font = load_font("display", int(width * 0.085))
        lines = wrap_text(draw, text, font, width - 2 * margin, max_lines=3)
        _draw_lines(draw, lines, margin, bar_y + 44, font,
                    text_rgb + (255,), int(width * 0.105))

    elif kind == "lockin":
        top, bottom = int(height * 0.10), int(height * 0.34)
        draw.rounded_rectangle([margin, top, width - margin, bottom],
                               radius=36, fill=panel)  # type: ignore[arg-type]
        head_font = load_font("body", int(width * 0.042))
        draw.text((margin + 40, top + 32), "IN THIS VIDEO", font=head_font,
                  fill=accent + (255,))
        body_font = load_font("body", int(width * 0.05))
        y = top + 100
        for number, step in enumerate((steps or [])[:4], start=1):
            draw.text((margin + 40, y), f"{number}", font=body_font, fill=accent + (255,))
            lines = wrap_text(draw, str(step), body_font, width - 2 * margin - 120, 1)
            if lines:
                draw.text((margin + 120, y), lines[0], font=body_font,
                          fill=text_rgb + (255,))
            y += int(width * 0.075)

    elif kind == "rehook":
        band_top, band_bottom = int(height * 0.36), int(height * 0.62)
        draw.rectangle([0, band_top, width, band_bottom], fill=(8, 8, 14, 155))
        font = load_font("display", int(width * 0.095))
        lines = wrap_text(draw, text, font, width - 2 * margin, max_lines=3)
        line_height = int(width * 0.115)
        total_h = line_height * len(lines)
        y = (band_top + band_bottom - total_h) // 2
        for line in lines:
            w = draw.textlength(line, font=font)
            draw.text(((width - w) / 2, y), line, font=font, fill=text_rgb + (255,))
            y += line_height
        draw.rounded_rectangle(
            [(width - 240) // 2, band_bottom - 48, (width + 240) // 2, band_bottom - 32],
            radius=8, fill=accent + (255,))

    elif kind == "closing":
        font = load_font("display", int(width * 0.07))
        lines = wrap_text(draw, text, font, width - 2 * margin, max_lines=3)
        line_height = int(width * 0.09)
        y = int(height * 0.30)
        draw.rounded_rectangle([margin, y - 40, margin + 160, y - 22],
                               radius=9, fill=accent + (255,))
        _draw_lines(draw, lines, margin, y, font, text_rgb + (255,), line_height)

    elif kind == "cta":
        top, bottom = int(height * 0.58), int(height * 0.88)
        draw.rounded_rectangle([margin, top, width - margin, bottom],
                               radius=40, fill=panel)  # type: ignore[arg-type]
        draw.rounded_rectangle([margin, top, width - margin, top + 16],
                               radius=8, fill=accent + (255,))
        x = margin + 48
        y = top + 56
        head_font = load_font("body", int(width * 0.042))
        draw.text((x, y), "FREE FOR YOU", font=head_font, fill=accent + (255,))
        y += int(width * 0.07)
        offer_font = load_font("body", int(width * 0.058))
        lines = wrap_text(draw, offer or text, offer_font, width - 2 * margin - 96, 3)
        y = _draw_lines(draw, lines, x, y, offer_font, text_rgb + (255,),
                        int(width * 0.075))
        y += 28
        pill_font = load_font("body", int(width * 0.05))
        pill_text = f"Comment {keyword}" if keyword else "Link in bio"
        pill_w = int(draw.textlength(pill_text, font=pill_font)) + 72
        draw.rounded_rectangle([x, y, x + pill_w, y + int(width * 0.085)],
                               radius=int(width * 0.042), fill=accent + (255,))
        draw.text((x + 36, y + int(width * 0.014)), pill_text, font=pill_font,
                  fill=tokens["on_accent"])  # type: ignore[arg-type]
        y += int(width * 0.115)
        url_font = load_font("body", int(width * 0.042))
        draw.text((x, y), url or "[add your link]", font=url_font, fill=subtext + (255,))

    else:
        raise ValueError(f"no card template for role {kind!r}")

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out)
    return out


def make_cards(
    boundaries: list[dict[str, Any]],
    out_dir: Path | str,
    *,
    palette: str = "",
    width: int = 1080,
    height: int = 1920,
) -> list[dict[str, Any]]:
    """Render timed overlay cards for hook/lockin/rehook/closing/cta sections."""
    steps = [str(b["onscreen"]) for b in boundaries if b.get("role") == "body"]
    overlays: list[dict[str, Any]] = []
    for boundary in boundaries:
        role = str(boundary.get("role") or "")
        if role == "body":
            continue
        magnet = boundary.get("lead_magnet") or {}
        path = Path(out_dir) / f"card_{int(boundary.get('index', 0)):02d}_{role}.png"
        render_card(
            role, path, palette=palette, width=width, height=height,
            text=str(boundary.get("onscreen") or ""),
            steps=steps,
            offer=str(magnet.get("offer") or ""),
            keyword=str(magnet.get("keyword") or ""),
            url=str(magnet.get("url") or ""),
        )
        overlays.append({
            "png": str(path),
            "start": float(boundary.get("start") or 0.0),
            "end": float(boundary.get("end") or 0.0),
            "role": role,
        })
    return overlays
