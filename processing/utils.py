"""Shared helpers: command execution, media probing, timecodes, and naming.

Everything here is dependency-free apart from FFmpeg/FFprobe binaries, which
are passed in explicitly so the pipeline can be unit tested without them.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

LOG = logging.getLogger("zero")

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


class ZeroError(RuntimeError):
    """Base class for expected, reportable pipeline failures."""


class CommandError(ZeroError):
    """A subprocess failed (or could not be started)."""

    def __init__(self, args: Sequence[str], returncode: int, output: str) -> None:
        self.args_list = list(args)
        self.returncode = returncode
        self.output = (output or "").strip()
        tail = "\n".join(self.output.splitlines()[-12:])
        super().__init__(
            f"command failed ({returncode}): {' '.join(self.args_list[:6])}"
            + (f"\n{tail}" if tail else "")
        )


def run(
    args: Sequence[str | os.PathLike[str]],
    *,
    timeout: float = 900,
    check: bool = True,
    cwd: str | os.PathLike[str] | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command without a shell, capturing UTF-8 output."""
    cmd = [str(a) for a in args]
    LOG.debug("exec: %s", " ".join(cmd))
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            creationflags=_CREATE_NO_WINDOW,
        )
    except FileNotFoundError as exc:
        raise CommandError(cmd, 127, str(exc)) from exc
    except subprocess.TimeoutExpired as exc:
        raise CommandError(cmd, 124, f"timed out after {timeout:g}s") from exc
    if check and proc.returncode != 0:
        raise CommandError(cmd, proc.returncode, proc.stderr or proc.stdout or "")
    return proc


def run_with_progress(
    args: Sequence[str | os.PathLike[str]],
    *,
    duration: float,
    on_progress: Callable[[float], None] | None = None,
    timeout: float = 3600,
    cwd: str | os.PathLike[str] | None = None,
) -> None:
    """Run FFmpeg, parsing ``-progress`` output into percentage callbacks.

    ``args`` must start with the ffmpeg executable and should include
    ``-loglevel error`` so the merged stdout stream stays parseable.
    """
    cmd = [str(a) for a in args]
    cmd[1:1] = ["-nostats", "-progress", "pipe:1"]
    LOG.debug("exec(progress): %s", " ".join(cmd))
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd) if cwd else None,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_CREATE_NO_WINDOW,
        )
    except FileNotFoundError as exc:
        raise CommandError(cmd, 127, str(exc)) from exc

    lines: list[str] = []
    last_reported = -5.0
    assert proc.stdout is not None
    try:
        for raw in proc.stdout:
            line = raw.strip()
            if not line:
                continue
            lines.append(line)
            if len(lines) > 400:
                lines = lines[-400:]
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            if key in {"out_time_ms", "out_time_us"}:
                try:
                    seconds = int(value) / 1_000_000
                except ValueError:
                    continue
                if duration > 0 and on_progress is not None:
                    pct = max(0.0, min(100.0, seconds / duration * 100.0))
                    if pct >= last_reported + 5 or pct >= 100:
                        last_reported = pct
                        on_progress(round(pct, 1))
            elif key == "progress" and value == "end" and on_progress is not None:
                on_progress(100.0)
        proc.wait(timeout=timeout)
    finally:
        try:
            proc.stdout.close()
        except Exception:  # noqa: BLE001 - pipe already drained
            pass
    if proc.returncode != 0:
        raise CommandError(cmd, proc.returncode, "\n".join(lines[-40:]))


# --------------------------------------------------------------------- media
def probe_json(ffprobe: str, path: str | os.PathLike[str]) -> dict[str, Any]:
    proc = run(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        timeout=120,
    )
    try:
        return json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:  # pragma: no cover - corrupt probe output
        raise ZeroError(f"ffprobe returned invalid JSON for {path}: {exc}") from exc


def _fraction(value: str | None) -> float:
    if not value or value in {"0/0", "N/A"}:
        return 0.0
    try:
        if "/" in value:
            num, den = value.split("/", 1)
            return float(num) / float(den) if float(den) else 0.0
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0


def _rotation(stream: dict[str, Any]) -> int:
    rotate = (stream.get("tags") or {}).get("rotate")
    if rotate is not None:
        try:
            return int(float(rotate)) % 360
        except (TypeError, ValueError):
            pass
    for item in stream.get("side_data_list") or []:
        if "rotation" in item:
            try:
                return int(float(item["rotation"])) % 360
            except (TypeError, ValueError):
                pass
    return 0


def media_info(ffprobe: str, path: str | os.PathLike[str]) -> dict[str, Any]:
    """Normalise the useful parts of an ffprobe report."""
    data = probe_json(ffprobe, path)
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format") or {}
    width = int(video.get("width") or 0) if video else 0
    height = int(video.get("height") or 0) if video else 0
    rotation = _rotation(video) if video else 0
    if rotation in {90, 270}:
        width, height = height, width
    duration = 0.0
    for candidate in (fmt.get("duration"), (video or {}).get("duration"), (audio or {}).get("duration")):
        try:
            duration = float(candidate)
        except (TypeError, ValueError):
            continue
        if duration > 0:
            break
    fps = 0.0
    if video:
        fps = _fraction(video.get("avg_frame_rate")) or _fraction(video.get("r_frame_rate"))
    size = 0
    try:
        size = int(fmt.get("size") or os.path.getsize(path))
    except (TypeError, ValueError, OSError):
        size = 0
    return {
        "path": str(path),
        "duration": round(duration, 3),
        "width": width,
        "height": height,
        "fps": round(fps, 4),
        "rotation": rotation,
        "video_codec": (video or {}).get("codec_name", ""),
        "pix_fmt": (video or {}).get("pix_fmt", ""),
        "has_video": bool(video),
        "has_audio": bool(audio),
        "audio_codec": (audio or {}).get("codec_name", ""),
        "audio_channels": int((audio or {}).get("channels") or 0),
        "audio_rate": int((audio or {}).get("sample_rate") or 0),
        "size_bytes": size,
        "format_name": fmt.get("format_name", ""),
    }


# ------------------------------------------------------------------ timecodes
_TIMESTAMP_PART = re.compile(r"^\d+(?:\.\d+)?$")


def parse_timestamp(value: Any) -> float:
    """Parse ``SS``, ``MM:SS`` or ``HH:MM:SS`` (fractional seconds allowed)."""
    if isinstance(value, bool):
        raise ValueError(f"invalid timestamp: {value!r}")
    if isinstance(value, (int, float)):
        seconds = float(value)
    else:
        text = str(value).strip()
        if not text:
            raise ValueError("timestamp is empty")
        parts = text.split(":")
        if len(parts) > 3:
            raise ValueError(f"invalid timestamp {value!r}: too many ':' parts")
        if not all(_TIMESTAMP_PART.match(p) for p in parts):
            raise ValueError(f"invalid timestamp {value!r}: use SS, MM:SS or HH:MM:SS")
        numbers = [float(p) for p in parts]
        if any(n < 0 for n in numbers):
            raise ValueError(f"invalid timestamp {value!r}: negative value")
        if len(parts) == 3:
            hours, minutes, seconds = numbers
            if minutes >= 60 or seconds >= 60:
                raise ValueError(f"invalid timestamp {value!r}: minutes/seconds must be < 60")
        elif len(parts) == 2:
            hours, minutes, seconds = 0.0, numbers[0], numbers[1]
            if seconds >= 60:
                raise ValueError(f"invalid timestamp {value!r}: seconds must be < 60")
        else:
            # A bare number is a second count (e.g. "75" == 75 seconds).
            hours, minutes, seconds = 0.0, 0.0, numbers[0]
        seconds = hours * 3600 + minutes * 60 + seconds
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError(f"invalid timestamp: {value!r}")
    return round(seconds, 3)


def ffmpeg_timestamp(seconds: float) -> str:
    """``HH:MM:SS.mmm`` — used by yt-dlp section downloads."""
    seconds = max(0.0, float(seconds))
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    whole = int(seconds % 60)
    millis = int(round((seconds - math.floor(seconds)) * 1000))
    if millis == 1000:
        whole += 1
        millis = 0
    return f"{hours:02d}:{minutes:02d}:{whole:02d}.{millis:03d}"


def compact_time(seconds: float) -> str:
    """Filename-friendly duration: ``75`` -> ``1m15s``."""
    total = int(round(max(0.0, float(seconds))))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h{minutes}m{secs}s"
    if minutes:
        return f"{minutes}m{secs}s"
    return f"{secs}s"


def clock(seconds: float) -> str:
    """``MM:SS`` display for dashboards."""
    seconds = max(0, int(round(seconds)))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


# ---------------------------------------------------------------------- naming
def slugify(text: str, max_length: int = 48) -> str:
    value = (text or "").strip().lower()
    value = re.sub(r"[^\w\s-]", "", value, flags=re.UNICODE)
    value = re.sub(r"[\s_]+", "-", value)
    value = re.sub(r"-{2,}", "-", value).strip("-")
    return (value[:max_length].rstrip("-")) or "clip"


def short_hash(text: str) -> str:
    return hashlib.sha1(str(text).encode("utf-8")).hexdigest()[:8]


def clip_filename(index: int, name: str, start: float, end: float, source: str) -> str:
    """Deterministic, collision-resistant output name for one source segment."""
    return (
        f"{index:02d}_{slugify(name, 40)}_"
        f"{compact_time(start)}-{compact_time(end)}_{short_hash(source)}.mp4"
    )


def sha1_file(path: str | os.PathLike[str], chunk: int = 1 << 20) -> str:
    digest = hashlib.sha1()
    with open(path, "rb") as handle:
        while block := handle.read(chunk):
            digest.update(block)
    return digest.hexdigest()


# ----------------------------------------------------------------- filesystem
def ensure_dir(path: str | os.PathLike[str]) -> Path:
    target = Path(path)
    target.mkdir(parents=True, exist_ok=True)
    return target


def atomic_replace(temp: str | os.PathLike[str], final: str | os.PathLike[str]) -> Path:
    """Replace ``final`` with a fully written temp file, atomically if possible."""
    src, dst = Path(temp), Path(final)
    ensure_dir(dst.parent)
    os.replace(src, dst)
    return dst


def disk_free_gb(path: str | os.PathLike[str]) -> float:
    target = Path(path)
    while not target.exists() and target.parent != target:
        target = target.parent
    usage = shutil.disk_usage(target)
    return round(usage.free / (1024 ** 3), 2)


def write_json(path: str | os.PathLike[str], data: Any) -> Path:
    target = Path(path)
    ensure_dir(target.parent)
    temp = target.with_suffix(target.suffix + ".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return atomic_replace(temp, target)


def read_json(path: str | os.PathLike[str], default: Any = None) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def human_bytes(size: int | float) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def even(value: float) -> int:
    number = int(round(value))
    return number if number % 2 == 0 else number - 1


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def nearest_existing(path: str | os.PathLike[str]) -> Path:
    target = Path(path)
    while not target.exists() and target.parent != target:
        target = target.parent
    return target


def format_float(value: float) -> str:
    return f"{float(value):.3f}".rstrip("0").rstrip(".") or "0"
