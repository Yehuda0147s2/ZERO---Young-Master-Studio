"""External render backends and video-style catalogue (read-only).

ZERO's video quality can be lifted by two external ecosystems:

- petergpt/cpp-3d-styles — a 630-style C++ film library with a
  "Code to Video (C++)" skill (find a look, study the recipe, adapt
  the technique, preview/review). Its films need a C++20 compiler.
- voyager-so/vork — a Rust/Vulkan GPU renderer (Metal/Vulkan).
  On Windows it requires a recent NVIDIA Vulkan GPU; the Intel
  integrated GPU in this machine is not a supported Vork target.

Neither toolchain is assumed here. This module reports, honestly and
without installing or downloading anything, what is actually present
on PATH / in the GPU, and documents the style techniques that have
been ported natively into ZERO's own renderer as presets
(``zero.character.QUALITY_PRESETS``: ``wet_night``, ``wet_enamel``)
plus the ``wet_night`` palette (``zero.theming.PALETTES``). The native
renderer remains the recommended backend: it is the only one that can
render the Young Master on this machine today, and the presence
validator (``zero.compositor``) regenerates poses with the same
preset, so styled exports still verify.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .character import QUALITY_PRESETS

CPP_TOOLS = ("cl", "g++", "clang++", "c++", "cmake")
CPP_STYLES_URL = "https://github.com/petergpt/cpp-3d-styles"
VORK_URL = "https://github.com/voyager-so/vork"

# Techniques carried over from the external libraries into ZERO's
# native renderer. Each entry names the preset a user selects via
# character_quality, the source recipe/example, and what was adapted.
STYLE_CATALOGUE: tuple[dict[str, Any], ...] = (
    {
        "id": "wet_night",
        "preset": "wet_night",
        "title": "Wet streets at night",
        "source": "cpp-3d-styles recipe 503 (Cinematography)",
        "source_url": CPP_STYLES_URL,
        "technique": (
            "Long, tight specular streaks (specular_power 48) with a "
            "turquoise fresnel rim against a warm key light, plus "
            "subtle per-part wear so highlights stay attached to the "
            "surface instead of swimming in screen space."
        ),
        "palette": "wet_night",
    },
    {
        "id": "wet_enamel",
        "preset": "wet_enamel",
        "title": "Wet enamel and brass",
        "source": "cpp-3d-styles examples/wet-enamel",
        "source_url": CPP_STYLES_URL,
        "technique": (
            "Very tight specular (specular_power 64), brass-tinted rim "
            "light, and the strongest per-part wear variation: stable "
            "integer-hash tone/specular jitter per triangle so wear "
            "moves with the part, as in the C++ example's part-number "
            "finish."
        ),
        "palette": None,
    },
)


def _which_all(names: tuple[str, ...]) -> dict[str, str | None]:
    """Resolve every named tool on PATH (None when absent)."""
    found: dict[str, str | None] = {}
    for name in names:
        path = shutil.which(name)
        found[name] = path
    return found


def _gpu_names() -> list[str]:
    """Best-effort GPU adapter names. Empty list when unknown.

    Windows: query Win32_VideoController via PowerShell CIM (the same
    source the doctor uses elsewhere). Other platforms: parse
    ``nvidia-smi -L`` when present. Never raises; never downloads.
    """
    names: list[str] = []
    try:
        if platform.system() == "Windows":
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-CimInstance Win32_VideoController).Name"],
                capture_output=True, text=True, timeout=8,
            )
            if proc.returncode == 0:
                names = [line.strip() for line in proc.stdout.splitlines()
                         if line.strip()]
        else:
            smi = shutil.which("nvidia-smi")
            if smi:
                proc = subprocess.run(
                    [smi, "-L"], capture_output=True, text=True, timeout=8)
                if proc.returncode == 0:
                    names = [line.strip() for line in proc.stdout.splitlines()
                             if line.strip()]
    except Exception:
        return []
    return names


def video_styles() -> dict[str, Any]:
    """Style catalogue: ported presets + how to select them."""
    styles = []
    for entry in STYLE_CATALOGUE:
        item = dict(entry)
        item["available"] = item["preset"] in QUALITY_PRESETS
        styles.append(item)
    return {
        "styles": styles,
        "presets": sorted(QUALITY_PRESETS),
        "select_via": (
            "character_quality option on a character workflow "
            "(draft|final|wet_night|wet_enamel), or "
            "quality_spec(spec, '<preset>') in-process. draft/final "
            "keep the original look; the style presets are opt-in."
        ),
        "validator_note": (
            "The presence validator regenerates poses with the same "
            "spec, so styled exports verify exactly like final ones."
        ),
    }


def render_backend_status() -> dict[str, Any]:
    """Honest readiness of native / C++ / Vork render backends."""
    cpp_tools = _which_all(CPP_TOOLS)
    compilers = {k: cpp_tools.get(k) for k in ("cl", "g++", "clang++", "c++")}
    has_compiler = any(compilers.values())
    vork_path = shutil.which("vork")
    # Vork's Windows install script drops a binary; also accept a
    # common install location even if PATH is stale in this shell.
    if not vork_path:
        candidate = Path.home() / ".vork" / "vork.exe"
        if candidate.is_file():
            vork_path = str(candidate)
    gpus = _gpu_names()
    has_nvidia = any("nvidia" in name.lower() for name in gpus)

    backends = [
        {
            "id": "native_python",
            "label": "ZERO native software renderer (numpy)",
            "available": True,
            "path": None,
            "requires": "numpy + Pillow (already required by ZERO)",
            "detail": (
                "zero/render3d.py rasteriser with opt-in style presets "
                "(wet_night, wet_enamel). This is the renderer the "
                "presence validator uses, so exports always verify."
            ),
        },
        {
            "id": "cpp_3d_styles",
            "label": "cpp-3d-styles C++ films (Code to Video skill)",
            "available": has_compiler,
            "path": compilers.get("g++") or compilers.get("clang++")
                    or compilers.get("cl"),
            "url": CPP_STYLES_URL,
            "requires": "A C++20 compiler (cl / g++ / clang++)",
            "tools": cpp_tools,
            "detail": (
                "630 numbered C++ style recipes; build a shot with "
                "tools/studio.py. Techniques from recipes 503 and "
                "examples/wet-enamel are already ported natively "
                "(see video_styles), so no compiler is needed to use "
                "those looks in ZERO."
            ),
        },
        {
            "id": "vork",
            "label": "Vork GPU renderer (Rust/Vulkan)",
            "available": bool(vork_path) and (has_nvidia or platform.system() != "Windows"),
            "path": vork_path,
            "url": VORK_URL,
            "requires": (
                "vork binary on PATH, plus a supported GPU: recent "
                "NVIDIA Vulkan on Windows (or Apple Silicon Metal / "
                "Linux Vulkan with ray queries)"
            ),
            "gpus": gpus,
            "nvidia_gpu_present": has_nvidia,
            "detail": (
                "Vork renders scene.json compositions on the GPU and "
                "exports MP4 (optionally in parallel chunks). ZERO "
                "does not shell out to it yet; this surface only "
                "reports readiness so the gap stays honest."
            ),
        },
    ]
    available_ids = [b["id"] for b in backends if b["available"]]
    return {
        "backends": backends,
        "available": available_ids,
        "recommended": "native_python",
        "gpus": gpus,
        "platform": platform.system(),
        "styles": video_styles(),
        "notes": [
            "Nothing is installed or downloaded by this check.",
            "External backends are reported, never silently required: "
            "every ZERO workflow keeps working on the native renderer.",
            "Porting a new external look into the native renderer "
            "(preset + palette + tests) is preferred over adding a "
            "toolchain dependency, per the Code to Video skill's "
            "'adapt the technique' step.",
        ],
    }
