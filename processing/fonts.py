"""Title font resolution.

ZERO never copies or redistributes fonts. It uses fonts that are already
installed on the machine (or explicitly placed in ``assets/fonts`` by the
operator under a compatible license). The resolved font is used by Pillow to
render title cards; subtitle styling uses a configurable font *family* so
libass/FFmpeg can resolve it from the system.
"""

from __future__ import annotations

import glob
import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

LOG = logging.getLogger("zero")

DEFAULT_CANDIDATES = [
    "assets/fonts/*.ttf",
    "assets/fonts/*.otf",
    # Windows
    "C:/Windows/Fonts/impact.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/seguibl.ttf",
    # Linux / macOS
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]


@dataclass
class FontChoice:
    path: Path | None
    detail: str

    @property
    def ok(self) -> bool:
        return self.path is not None


def _expand(candidate: str, root: Path) -> list[Path]:
    text = os.path.expanduser(str(candidate))
    path = Path(text)
    if not path.is_absolute():
        path = root / path
    pattern = str(path)
    if any(ch in pattern for ch in "*?["):
        return [Path(p) for p in sorted(glob.glob(pattern))]
    return [path]


def resolve_font(config: Any) -> FontChoice:
    """Return the first existing font path from ``titles.font_candidates``."""
    root = Path(getattr(config, "root", "."))
    candidates: Sequence[str] = config.get("titles.font_candidates", DEFAULT_CANDIDATES)
    explicit = config.get("titles.font_path")
    if explicit:
        candidates = [explicit, *candidates]
    for candidate in candidates:
        for path in _expand(str(candidate), root):
            if path.is_file() and path.suffix.lower() in {".ttf", ".otf", ".ttc"}:
                return FontChoice(path.resolve(), f"using {path.name}")
    return FontChoice(None, "no title font found; Pillow default font will be used")


def font_family_name(path: Path | None, fallback: str = "Arial") -> str:
    """Best-effort family name for libass subtitle styling."""
    if path is not None:
        try:
            from PIL import ImageFont

            family, _style = ImageFont.truetype(str(path), 24).getname()
            if family:
                return family
        except Exception:  # noqa: BLE001 - optional font introspection
            LOG.debug("could not read font family from %s", path)
    if sys.platform == "win32" and fallback.lower() in {"arial", "impact", "segoe ui"}:
        return fallback
    return fallback


def subtitle_font_family(config: Any) -> str:
    explicit = config.get("subtitles.font", "")
    if explicit:
        return str(explicit)
    if sys.platform == "win32":
        return "Arial"
    return "DejaVu Sans"
