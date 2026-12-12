"""Environment detection: binaries, Python packages, fonts, disk, writability."""

from __future__ import annotations

import importlib.util
import logging
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import PROJECT_NAME, __version__
from .fonts import FontChoice, resolve_font
from .utils import (
    CommandError,
    disk_free_gb,
    human_bytes,
    nearest_existing,
    run,
)

LOG = logging.getLogger("zero")

MIN_PYTHON = (3, 11)


@dataclass
class Binaries:
    ffmpeg: str | None = None
    ffprobe: str | None = None
    ytdlp: list[str] | None = None
    ytdlp_detail: str = "not found"

    @property
    def media_ready(self) -> bool:
        return bool(self.ffmpeg and self.ffprobe)


@dataclass
class Check:
    key: str
    label: str
    ok: bool
    required: bool
    detail: str
    hint: str = ""


@dataclass
class EnvironmentReport:
    checks: list[Check]
    binaries: Binaries
    font: FontChoice
    free_gb: float
    platform_text: str
    project: str
    version: str = __version__
    encoders: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return all(check.ok for check in self.checks if check.required)

    @property
    def missing_required(self) -> list[Check]:
        return [c for c in self.checks if c.required and not c.ok]

    def check(self, key: str) -> Check | None:
        return next((c for c in self.checks if c.key == key), None)

    @property
    def environment_status(self) -> str:
        return "READY" if self.ready else "BLOCKED"

    @property
    def dependencies_status(self) -> str:
        required_pkgs = [c for c in self.checks if c.key in {"yaml", "pillow", "ffmpeg", "ffprobe", "ytdlp"} and c.required]
        return "READY" if all(c.ok for c in required_pkgs) else "MISSING"

    def as_dict(self) -> dict[str, Any]:
        return {
            "ready": self.ready,
            "platform": self.platform_text,
            "project": self.project,
            "version": self.version,
            "free_gb": self.free_gb,
            "font": str(self.font.path) if self.font.path else None,
            "font_detail": self.font.detail,
            "binaries": {
                "ffmpeg": self.binaries.ffmpeg,
                "ffprobe": self.binaries.ffprobe,
                "ytdlp": self.binaries.ytdlp,
                "ytdlp_detail": self.binaries.ytdlp_detail,
            },
            "encoders": self.encoders,
            "checks": [
                {
                    "key": c.key, "label": c.label, "ok": c.ok,
                    "required": c.required, "detail": c.detail, "hint": c.hint,
                }
                for c in self.checks
            ],
        }


def _configured_binary(config: Any, key: str, env_name: str, fallback: str) -> str | None:
    configured = str(config.get(f"tools.{key}", "") or "").strip()
    if configured:
        candidate = config.resolve(configured)
        if candidate.is_file():
            return str(candidate)
        LOG.warning("configured %s path does not exist: %s", key, candidate)
    env_value = os.environ.get(env_name, "").strip()
    if env_value:
        candidate = Path(os.path.expanduser(env_value))
        if candidate.is_file():
            return str(candidate)
    return shutil.which(fallback)


def detect_binaries(config: Any) -> Binaries:
    ffmpeg = _configured_binary(config, "ffmpeg", "ZERO_FFMPEG", "ffmpeg")
    ffprobe = _configured_binary(config, "ffprobe", "ZERO_FFPROBE", "ffprobe")

    ytdlp: list[str] | None = None
    detail = "not found"
    configured = str(config.get("tools.ytdlp", "") or "").strip()
    env_value = os.environ.get("ZERO_YTDLP", "").strip()
    if configured:
        candidate = config.resolve(configured)
        if candidate.is_file():
            ytdlp, detail = [str(candidate)], f"configured binary {candidate.name}"
    elif env_value:
        candidate = Path(os.path.expanduser(env_value))
        if candidate.is_file():
            ytdlp, detail = [str(candidate)], f"ZERO_YTDLP={candidate.name}"
    if ytdlp is None and importlib.util.find_spec("yt_dlp") is not None:
        ytdlp = [sys.executable, "-m", "yt_dlp"]
        detail = "python -m yt_dlp"
    if ytdlp is None:
        exe = shutil.which("yt-dlp")
        if exe:
            ytdlp, detail = [exe], exe
    return Binaries(ffmpeg=ffmpeg, ffprobe=ffprobe, ytdlp=ytdlp, ytdlp_detail=detail)


def _probe_version(cmd: list[str], timeout: float = 30) -> tuple[bool, str]:
    try:
        proc = run([*cmd, "-version"], timeout=timeout, check=False)
        if proc.returncode == 0:
            first = (proc.stdout or proc.stderr or "").splitlines()
            return True, first[0].strip() if first else "ok"
        lines = (proc.stderr or proc.stdout or "unknown error").strip().splitlines()
        return False, lines[-1] if lines else "unknown error"
    except CommandError as exc:
        return False, str(exc)


def _ffmpeg_encoders(ffmpeg: str) -> tuple[list[str], str]:
    try:
        proc = run([ffmpeg, "-hide_banner", "-encoders"], timeout=60, check=False)
        names: list[str] = []
        for line in (proc.stdout or "").splitlines():
            parts = line.split()
            if len(parts) >= 2 and line.startswith(" ") and parts[1] not in {"=", "......"}:
                names.append(parts[1].lower())
        return names, "available" if proc.returncode == 0 else "ffmpeg -encoders failed"
    except CommandError as exc:  # pragma: no cover - binary already verified
        return [], str(exc)


def _package_check(module: str, label: str, required: bool, hint: str) -> Check:
    try:
        found = importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        found = False
    return Check(module, label, found, required, "installed" if found else "not installed", hint)


def _font_check(config: Any) -> tuple[Check, FontChoice]:
    choice = resolve_font(config)
    return (
        Check(
            "title_font",
            "Title font",
            choice.ok,
            False,
            choice.detail,
            "Add an OFL/owned .ttf to assets/fonts or set titles.font_path.",
        ),
        choice,
    )


def _writable_check(config: Any) -> Check:
    targets = [
        config.path("paths.output_shorts"),
        config.path("paths.output_compilations"),
        config.path("paths.output_metadata"),
        config.path("paths.downloads"),
    ]
    failures: list[str] = []
    for target in targets:
        probe_dir = nearest_existing(target)
        try:
            probe_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=probe_dir, prefix=".zero-write-", delete=True):
                pass
        except OSError as exc:
            failures.append(f"{probe_dir}: {exc}")
    return Check(
        "writable",
        "Output permissions",
        not failures,
        True,
        "output, download and metadata folders are writable" if not failures else "; ".join(failures),
        "Run from a normal user account and check folder permissions.",
    )


def _disk_check(config: Any) -> tuple[Check, float]:
    root = config.path("paths.output_shorts")
    free = disk_free_gb(root)
    required = float(config.get("safety.min_free_gb", 2.0))
    return (
        Check(
            "disk",
            "Free disk space",
            free >= required,
            True,
            f"{free:.2f} GB free (minimum {required:g} GB)",
            "Free up disk space before rendering long clips.",
        ),
        free,
    )


def inspect_environment(
    config: Any,
    *,
    need_download: bool = False,
    check_writable: bool = True,
) -> EnvironmentReport:
    binaries = detect_binaries(config)
    checks: list[Check] = []
    encoders: list[str] = []

    py_ok = sys.version_info >= MIN_PYTHON
    checks.append(Check(
        "python", "Python", py_ok, True,
        f"{platform.python_version()} ({sys.executable})",
        f"Install Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer.",
    ))

    for key, label, binary, hint in (
        ("ffmpeg", "FFmpeg", binaries.ffmpeg, "Install FFmpeg and make sure ffmpeg is on PATH."),
        ("ffprobe", "FFprobe", binaries.ffprobe, "FFprobe ships with FFmpeg; install both together."),
    ):
        if binary:
            ok, detail = _probe_version([binary])
            checks.append(Check(key, label, ok, True, f"{binary} — {detail}", hint))
        else:
            checks.append(Check(key, label, False, True, "not found on PATH", hint))

    ytdlp_ok = binaries.ytdlp is not None
    ytdlp_detail = binaries.ytdlp_detail
    if ytdlp_ok:
        try:
            proc = run([*binaries.ytdlp, "--version"], timeout=60, check=False)  # type: ignore[list-item]
            if proc.returncode == 0 and (proc.stdout or "").strip():
                ytdlp_detail = f"{binaries.ytdlp_detail} (yt-dlp {(proc.stdout or '').strip()})"
            else:
                ytdlp_ok = False
                ytdlp_detail = f"{binaries.ytdlp_detail} — version check failed"
        except Exception as exc:  # noqa: BLE001 - adapter failure must not crash --check
            ytdlp_ok = False
            ytdlp_detail = f"{binaries.ytdlp_detail} — {exc}"
    checks.append(Check(
        "ytdlp", "yt-dlp", ytdlp_ok, need_download, ytdlp_detail,
        "pip install yt-dlp (only needed for URL sources).",
    ))

    checks.append(_package_check("yaml", "PyYAML", True, "pip install PyYAML"))
    checks.append(_package_check("PIL", "Pillow", True, "pip install Pillow"))
    checks.append(_package_check("cv2", "OpenCV (content-aware crop)", False, "Optional: pip install opencv-python-headless"))
    checks.append(_package_check("faster_whisper", "faster-whisper (captions)", False, "Optional: pip install faster-whisper"))

    if binaries.ffmpeg:
        encoders, encoder_detail = _ffmpeg_encoders(binaries.ffmpeg)
        wanted = str(config.get("video.codec", "libx264")).lower()
        has_codec = wanted in encoders if encoders else False
        checks.append(Check(
            "video_codec", f"Encoder {wanted}", has_codec, True,
            f"{wanted} available" if has_codec else f"{wanted} not listed by ffmpeg -encoders ({encoder_detail})",
            "Install an FFmpeg build with libx264.",
        ))

    font_check, font = _font_check(config)
    checks.append(font_check)

    if check_writable:
        checks.append(_writable_check(config))
    disk_check, free = _disk_check(config)
    checks.append(disk_check)

    platform_text = (
        f"{platform.system()} {platform.release()} ({platform.machine()}), "
        f"{os.cpu_count() or 1} CPU threads"
    )
    return EnvironmentReport(
        checks=checks,
        binaries=binaries,
        font=font,
        free_gb=free,
        platform_text=platform_text,
        project=PROJECT_NAME,
        encoders=sorted(set(encoders)),
    )


def format_report(report: EnvironmentReport) -> str:
    lines = [
        f"[{report.project}] environment check  (v{report.version})",
        f"Host: {report.platform_text}",
        f"Verdict: {'READY' if report.ready else 'BLOCKED'}",
        "",
    ]
    width = max(len(c.label) for c in report.checks) if report.checks else 10
    for check in report.checks:
        status = "OK  " if check.ok else ("FAIL" if check.required else "WARN")
        lines.append(f"  [{status}] {check.label:<{width}}  {check.detail}")
        if not check.ok and check.hint:
            lines.append(f"         -> {check.hint}")
    if report.missing_required:
        lines.append("")
        lines.append("Fix the FAIL items above before rendering.")
    if report.font.path:
        lines.append("")
        lines.append(f"Title font: {report.font.path}")
    return "\n".join(lines)
