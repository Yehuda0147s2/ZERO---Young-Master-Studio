"""Media probing helpers built on FFprobe.

The vintage pipeline has its own probe in ``processing.utils``; this module is
the platform's independent, JSON-based probe so the new code does not depend on
the old module's return shape.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..errors import ValidationError


def find_binary(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for candidate in (Path("C:/ProgramData/chocolatey/bin") / f"{name}.exe",):
        if candidate.is_file():
            return str(candidate)
    return None


def ffprobe_path() -> str:
    path = find_binary("ffprobe")
    if not path:
        raise ValidationError("FFprobe is not on PATH; cannot inspect media")
    return path


def ffmpeg_path() -> str:
    path = find_binary("ffmpeg")
    if not path:
        raise ValidationError("FFmpeg is not on PATH; cannot render media")
    return path


def probe(path: Path | str) -> dict[str, Any]:
    """Return a normalised description of a media file.

    Keys: ``ok``, ``duration``, ``width``, ``height``, ``fps``, ``video_codec``,
    ``audio_codec``, ``has_video``, ``has_audio``, ``bitrate``, ``error``.
    """
    target = Path(path)
    result: dict[str, Any] = {
        "ok": False,
        "path": str(target),
        "duration": 0.0,
        "width": 0,
        "height": 0,
        "fps": 0.0,
        "video_codec": "",
        "audio_codec": "",
        "has_video": False,
        "has_audio": False,
        "bitrate": 0,
        "error": "",
    }
    if not target.is_file():
        result["error"] = "file not found"
        return result
    cmd = [
        ffprobe_path(), "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(target),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        result["error"] = (proc.stderr or "ffprobe failed").strip().splitlines()[-1]
        return result
    try:
        data = json.loads(proc.stdout or "{}")
    except ValueError:
        result["error"] = "ffprobe returned invalid JSON"
        return result

    fmt = data.get("format") or {}
    result["duration"] = float(fmt.get("duration") or 0.0)
    result["bitrate"] = int(float(fmt.get("bit_rate") or 0))
    for stream in data.get("streams") or []:
        kind = stream.get("codec_type")
        if kind == "video" and not result["has_video"]:
            result["has_video"] = True
            result["video_codec"] = stream.get("codec_name") or ""
            result["width"] = int(stream.get("width") or 0)
            result["height"] = int(stream.get("height") or 0)
            rate = stream.get("r_frame_rate") or "0/1"
            try:
                num, den = rate.split("/")
                result["fps"] = round(float(num) / float(den), 3) if float(den) else 0.0
            except (ValueError, ZeroDivisionError):
                result["fps"] = 0.0
        elif kind == "audio" and not result["has_audio"]:
            result["has_audio"] = True
            result["audio_codec"] = stream.get("codec_name") or ""
    result["ok"] = bool(result["has_video"] or result["has_audio"])
    return result


def extract_poster(video: Path | str, out_path: Path | str,
                   timestamp: float = 1.0) -> Path:
    """Extract one PNG poster frame from ``video`` at ``timestamp`` seconds."""
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{max(0.0, float(timestamp)):.3f}", "-i", str(video),
        "-frames:v", "1", str(target),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0 or not target.is_file():
        tail = (proc.stderr or "ffmpeg poster extraction failed").strip().splitlines()[-1]
        raise RuntimeError(f"poster extraction failed: {tail}")
    return target


def poster_timestamp(duration: float) -> float:
    """A representative in-clip moment for a poster: a quarter in, clamped."""
    span = max(0.0, float(duration))
    return min(max(span * 0.25, 0.05), max(span - 0.05, 0.05))


def sha256_file(path: Path | str, chunk: int = 1 << 20) -> str:
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(chunk)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()
