"""Shared design tokens: palettes used by templates and backgrounds alike.

Keeping one token source guarantees the background, the section cards and
the character palette never clash. Colours are chosen so every palette's
top edge stays bright enough that the quality gate's letterbox detector
cannot mistake a backdrop for black bars.
"""

from __future__ import annotations

from .errors import ValidationError

Rgb = tuple[int, int, int]


def _rgb(hex_color: str) -> Rgb:
    value = hex_color.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


PALETTES: dict[str, dict[str, object]] = {
    "creator_vivid": {
        "top": "#2f80ed", "bottom": "#7b2ff7", "accent": "#ffd166",
        "glow": "#56ccf2", "text": "#ffffff", "subtext": "#dbeafe",
        "panel": (16, 20, 43, 215), "on_accent": (26, 22, 10),
    },
    "cinematic": {
        "top": "#46587e", "bottom": "#232c47", "accent": "#f5c542",
        "glow": "#7fb2f0", "text": "#f8f9ff", "subtext": "#c3cdea",
        "panel": (10, 13, 24, 220), "on_accent": (24, 18, 2),
    },
    "clean_light": {
        "top": "#ffffff", "bottom": "#d9e4ff", "accent": "#2563eb",
        "glow": "#93c5fd", "text": "#111827", "subtext": "#374151",
        "panel": (255, 255, 255, 228), "on_accent": (255, 255, 255),
    },
    # Adapted from cpp-3d-styles recipe 503 "Wet streets at night":
    # rain-dark street blue opening to a brighter horizon edge (top
    # stays well above the letterbox detector's near-black threshold),
    # gold accent against turquoise glow.
    "wet_night": {
        "top": "#35507a", "bottom": "#101426", "accent": "#ffd166",
        "glow": "#38e1c6", "text": "#f5f9ff", "subtext": "#cfe8ff",
        "panel": (8, 12, 28, 228), "on_accent": (26, 22, 10),
    },
}

DEFAULT_PALETTE = "creator_vivid"


def get_palette(name: str = "") -> dict[str, object]:
    key = (name or DEFAULT_PALETTE).strip().lower()
    if key not in PALETTES:
        raise ValidationError(
            f"unknown palette {name!r}; choose from {sorted(PALETTES)}")
    palette = dict(PALETTES[key])
    palette["name"] = key
    for field in ("top", "bottom", "accent", "glow", "text", "subtext"):
        palette[f"{field}_rgb"] = _rgb(str(palette[field]))
    return palette
