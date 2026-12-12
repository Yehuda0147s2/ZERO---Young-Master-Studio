"""Music Studio planning and track analysis (Phase 10).

Advisory layer over ``zero.music`` (procedural, sample-free synthesis) and
Music Studio provenance. ``plan()`` maps a request to deterministic
compose parameters (style/BPM/bars) with an estimated duration; it never
synthesises audio. ``analyze()`` measures a WAV (duration/channels/peak)
and cross-checks its provenance manifest. ``project_report()`` inventories
a project's audio assets plus generated beds under ``assets/music/``.

Licensing stays strict: tracks without a verifiable manifest are reported
as unverified, never upgraded by guesswork.
"""

from __future__ import annotations

import math
import wave
from pathlib import Path
from typing import Any

import numpy as np

from .errors import ValidationError
from .music import NOTES, STYLES

_STYLE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "lofi": ("lofi", "lo-fi", "calm", "chill", "relax", "coffee", "study", "sleep"),
    "driving": ("driving", "energy", "workout", "run", "gym", "hype", "sport"),
    "cinematic": ("cinematic", "epic", "film", "trailer", "dramatic", "orchestra"),
}
_STYLE_DEFAULTS: dict[str, dict[str, Any]] = {
    "cinematic": {"bpm": 92, "bars": 8},
    "lofi": {"bpm": 78, "bars": 8},
    "driving": {"bpm": 118, "bars": 8},
}


def _validate_bpm(bpm: Any) -> int:
    if isinstance(bpm, bool) or not isinstance(bpm, int):
        raise ValidationError("bpm must be an integer")
    if not (40 <= bpm <= 200):
        raise ValidationError("bpm must be between 40 and 200")
    return bpm


def _validate_bars(bars: Any) -> int:
    if isinstance(bars, bool) or not isinstance(bars, int):
        raise ValidationError("bars must be an integer")
    if not (1 <= bars <= 64):
        raise ValidationError("bars must be between 1 and 64")
    return bars


class MusicPlanner:
    """Planning/analysis over a ZeroStudio (or a Music Studio instance)."""

    def __init__(self, studio: Any) -> None:
        self.studio = studio

    # ------------------------------------------------------------------ plan
    def plan(
        self,
        request: str = "",
        *,
        target_seconds: float | None = None,
        style: str | None = None,
        bpm: int | None = None,
        bars: int | None = None,
        key: str = "A",
        mode: str = "minor",
        seed: int = 7,
    ) -> dict[str, Any]:
        text = str(request or "").lower()
        matched: list[str] = []
        chosen_style = style
        if chosen_style is None:
            chosen_style = "cinematic"
            for name, keywords in _STYLE_KEYWORDS.items():
                hits = [kw for kw in keywords if kw in text]
                if hits:
                    chosen_style = name
                    matched = hits
                    break
        elif chosen_style not in STYLES:
            raise ValidationError(
                f"unknown style {chosen_style!r}; choose from {sorted(STYLES)}")
        if not str(key or "") or key[0].upper() not in NOTES:
            raise ValidationError(f"key must start with one of {sorted(NOTES)}")
        if mode not in ("minor", "major"):
            raise ValidationError("mode must be 'minor' or 'major'")
        if target_seconds is not None:
            if isinstance(target_seconds, bool) or not isinstance(target_seconds, (int, float)):
                raise ValidationError("target_seconds must be a number")
            if not (0 < float(target_seconds) <= 86400):
                raise ValidationError("target_seconds must be > 0 and <= 86400")

        defaults = _STYLE_DEFAULTS[chosen_style]
        bpm_value = _validate_bpm(bpm) if bpm is not None else defaults["bpm"]
        bar_seconds = 4 * 60.0 / bpm_value
        if bars is not None:
            bars_value = _validate_bars(bars)
        elif target_seconds is not None:
            bars_value = max(1, min(64, math.ceil(float(target_seconds) / bar_seconds)))
        else:
            bars_value = defaults["bars"]
        duration = round(bar_seconds * bars_value, 3)
        loops = None
        if target_seconds is not None:
            loops = max(1, math.ceil(float(target_seconds) / duration)) if duration else None
        return {
            "request": request,
            "style": chosen_style,
            "bpm": bpm_value,
            "bars": bars_value,
            "key": key,
            "mode": mode,
            "seed": seed,
            "bar_seconds": round(bar_seconds, 3),
            "duration_est_seconds": duration,
            "target_seconds": float(target_seconds) if target_seconds is not None else None,
            "loops_to_cover_target": loops,
            "matched_keywords": matched,
            "provenance_note": "original synthesis; no samples; keep the manifest with the edit",
        }

    def styles(self) -> list[dict[str, Any]]:
        out = []
        for name, params in STYLES.items():
            out.append({
                "style": name,
                "progression": params["progression"],
                "default_bpm": _STYLE_DEFAULTS[name]["bpm"],
                "default_bars": _STYLE_DEFAULTS[name]["bars"],
            })
        return out

    # ------------------------------------------------------------------ analyze
    def analyze(self, path: str | Path) -> dict[str, Any]:
        target = Path(path)
        if not target.is_file():
            from .errors import NotFound

            raise NotFound(f"audio file not found: {target}")
        problems: list[str] = []
        info: dict[str, Any] = {
            "path": str(target),
            "channels": None,
            "sample_rate": None,
            "duration_seconds": None,
            "peak_dbfs": None,
        }
        if target.suffix.lower() != ".wav":
            problems.append("only .wav analysis is supported; other formats are not measured")
        else:
            try:
                with wave.open(str(target), "rb") as handle:
                    frames = handle.getnframes()
                    rate = handle.getframerate()
                    info["channels"] = handle.getnchannels()
                    info["sample_rate"] = rate
                    info["duration_seconds"] = round(frames / rate, 3) if rate else None
                    if handle.getsampwidth() == 2 and frames:
                        raw = handle.readframes(frames)
                        samples = np.frombuffer(raw, dtype=np.int16)
                        peak = float(np.abs(samples).max()) / 32767.0 if samples.size else 0.0
                        info["peak_dbfs"] = round(20 * float(np.log10(max(peak, 1e-9))), 2)
            except (wave.Error, EOFError) as exc:
                problems.append(f"unreadable WAV: {exc}")
        provenance_doc = self.studio.studios.get("music").provenance(str(target))
        provenance = provenance_doc.get("provenance") or {}
        verified = provenance.get("license") not in (None, "unverified")
        if not verified:
            problems.append("no verifiable provenance manifest; licence unconfirmed")
        return {
            **info,
            "provenance": provenance,
            "verified": verified,
            "problems": problems,
            "ready": not problems,
        }

    def project_report(self, project_id: str) -> dict[str, Any]:
        studio = self.studio
        project = studio.projects.get(project_id)  # NotFound propagates
        paths: dict[str, Path] = {}
        for asset in studio.assets.list(project_id, kind="audio"):
            paths[asset.path] = Path(asset.path)
        music_dir = Path(project.root) / "assets" / "music"
        if music_dir.is_dir():
            for wav in sorted(music_dir.glob("*.wav")):
                paths[str(wav)] = wav
        tracks = []
        for path in paths.values():
            if path.is_file():
                tracks.append(self.analyze(path))
        return {
            "project_id": project_id,
            "tracks": tracks,
            "summary": {
                "count": len(tracks),
                "verified": sum(1 for t in tracks if t["verified"]),
                "total_duration_seconds": round(sum(
                    float(t["duration_seconds"] or 0.0) for t in tracks), 3),
            },
        }
