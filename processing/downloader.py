"""Authorized footage acquisition: local files and timestamped yt-dlp sections.

The downloader never bypasses DRM or access controls and never copies full
videos when a section was requested. yt-dlp is invoked as an argument array
(no shell), and every download is verified with FFprobe before use.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlparse

from .config import Clip, Config
from .environment import Binaries
from .utils import (
    CommandError,
    ZeroError,
    ensure_dir,
    ffmpeg_timestamp,
    media_info,
    read_json,
    run,
    short_hash,
    write_json,
)

LOG = logging.getLogger("zero")

FORMAT_SELECTOR = (
    "bestvideo[ext=mp4][vcodec^=avc1][height<=1080]+bestaudio[ext=m4a]/"
    "bestvideo[ext=mp4][height<=1080]+bestaudio/"
    "best[ext=mp4]/best"
)

# Identify the tool politely instead of disguising it as a browser. Some hosts
# rate-limit anonymous browser user agents aggressively.
USER_AGENT = "ZERO/1.0 (local authorized-footage pipeline)"


@dataclass
class SourceResult:
    clip: Clip
    path: Path
    trim_start: float
    trim_end: float
    duration: float
    media: dict[str, Any]
    from_cache: bool
    origin: str

    @property
    def requested_duration(self) -> float:
        return round(self.trim_end - self.trim_start, 3)


def download_cache_key(clip: Clip) -> str:
    return short_hash(f"{clip.url}|{clip.start:.3f}|{clip.end:.3f}|{clip.index}")


def build_ytdlp_args(binaries: Binaries, clip: Clip, output_template: str) -> list[str]:
    """Build a safe yt-dlp argument list for one timestamped section."""
    if not binaries.ytdlp:
        raise ZeroError("yt-dlp is not available; install it or use local_file sources")
    if not clip.url:
        raise ZeroError(f"clip {clip.name!r} has no URL")
    section = f"*{ffmpeg_timestamp(clip.start)}-{ffmpeg_timestamp(clip.end)}"
    return [
        *binaries.ytdlp,
        "--no-playlist",
        "--newline",
        "--user-agent", USER_AGENT,
        "--format", FORMAT_SELECTOR,
        "--download-sections", section,
        "--force-keyframes-at-cuts",
        "--merge-output-format", "mp4",
        "--remux-video", "mp4",
        "--retries", "3",
        "--fragment-retries", "3",
        "--retry-sleep", "2",
        "--output", output_template,
        "--", clip.url,
    ]


def looks_like_media_file(url: str) -> bool:
    """True when the URL is a direct media file rather than a page/player."""
    suffix = Path(urlparse(url).path).suffix.lower()
    return suffix in {".webm", ".mp4", ".mov", ".m4v", ".mkv"}


def build_ffmpeg_section_args(
    binaries: Binaries,
    clip: Clip,
    target: Path,
    *,
    crf: int = 18,
    preset: str = "veryfast",
) -> list[str]:
    """Build a sequential FFmpeg fallback for hosts that reject range seeks.

    ``-ss`` and ``-t`` deliberately follow ``-i`` so FFmpeg reads the stream
    forward instead of issuing a burst of HTTP range requests. Only the media
    up to the requested end time is read; it never fetches the whole file.
    """
    if not binaries.ffmpeg:
        raise ZeroError("FFmpeg is not available; cannot acquire the section")
    if not clip.url:
        raise ZeroError(f"clip {clip.name!r} has no URL")
    return [
        binaries.ffmpeg,
        "-y", "-hide_banner", "-loglevel", "error",
        "-user_agent", USER_AGENT,
        "-i", clip.url,
        "-ss", f"{clip.start:.3f}",
        "-t", f"{clip.duration:.3f}",
        "-c:v", "libx264", "-preset", preset, "-crf", str(int(crf)),
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(target),
    ]


class Downloader:
    def __init__(
        self,
        config: Config,
        binaries: Binaries,
        *,
        force: bool = False,
        progress: Callable[[str, int, int], None] | None = None,
    ) -> None:
        self.config = config
        self.binaries = binaries
        self.force = force
        self.progress = progress
        self.downloads_dir = ensure_dir(config.path("paths.downloads"))
        self.cache_path = self.downloads_dir / ".cache.json"
        self.cache: dict[str, Any] = read_json(self.cache_path, {}) or {}

    # ------------------------------------------------------------------ public
    def prepare(self, clip: Clip, *, position: int = 1, total: int | None = None) -> SourceResult:
        total = total or 1
        if self.config.get("safety.require_rights_attestation", True) and not clip.rights:
            raise ZeroError(f"clip {clip.name!r} has no rights attestation; refusing to process")
        if clip.local_file is not None:
            result = self._local(clip)
        else:
            result = self._download(clip, position=position, total=total)
        self._log_result(result, position, total)
        return result

    def prepare_all(self, clips: Iterable[Clip]) -> tuple[list[SourceResult], list[dict[str, Any]]]:
        clips = list(clips)
        results: list[SourceResult] = []
        failures: list[dict[str, Any]] = []
        for position, clip in enumerate(clips, start=1):
            try:
                results.append(self.prepare(clip, position=position, total=len(clips)))
            except Exception as exc:  # noqa: BLE001 - report every failed clip, never skip silently
                LOG.error("clip %s failed during acquisition: %s", clip.name, exc)
                failures.append({"clip": clip.name, "index": clip.index, "stage": "download", "error": str(exc)})
                if self.progress:
                    self.progress("Acquisition failed", position, len(clips))
        return results, failures

    # ------------------------------------------------------------------ local
    def _local(self, clip: Clip) -> SourceResult:
        assert clip.local_file is not None
        path = clip.local_file
        if not path.is_file():
            raise ZeroError(f"local footage not found: {path}")
        media = media_info(self.binaries.ffprobe, path)  # type: ignore[arg-type]
        if not media["has_video"]:
            raise ZeroError(f"local footage has no video stream: {path}")
        if media["duration"] <= 0:
            raise ZeroError(f"could not read duration for {path}")
        tolerance = 0.25
        if clip.start >= media["duration"]:
            raise ZeroError(
                f"{clip.name}: start {clip.start:g}s is beyond the source duration "
                f"({media['duration']:.2f}s)"
            )
        if clip.end > media["duration"] + tolerance:
            raise ZeroError(
                f"{clip.name}: end {clip.end:g}s is beyond the source duration "
                f"({media['duration']:.2f}s); shorten the range"
            )
        trim_end = min(clip.end, media["duration"])
        LOG.info(
            "using local footage %s [%s - %s]",
            path.name,
            ffmpeg_timestamp(clip.start),
            ffmpeg_timestamp(trim_end),
        )
        return SourceResult(
            clip=clip,
            path=path,
            trim_start=clip.start,
            trim_end=trim_end,
            duration=round(trim_end - clip.start, 3),
            media=media,
            from_cache=True,
            origin="local",
        )

    # --------------------------------------------------------------- download
    def _download(self, clip: Clip, *, position: int, total: int) -> SourceResult:
        assert clip.url is not None
        key = download_cache_key(clip)
        filename = clip.output_name
        expected = clip.duration
        cached = self.cache.get(key)

        existing = self.downloads_dir / filename
        if not self.force and existing.is_file() and existing.stat().st_size > 0:
            try:
                media = media_info(self.binaries.ffprobe, existing)  # type: ignore[arg-type]
                if media["has_video"] and media["duration"] >= expected - 0.75:
                    self._remember(key, clip, existing, media)
                    return SourceResult(
                        clip=clip, path=existing, trim_start=0.0, trim_end=expected,
                        duration=expected, media=media, from_cache=True, origin="download-cache",
                    )
                LOG.warning("cached download is unusable, re-downloading: %s", existing.name)
            except Exception as exc:  # noqa: BLE001 - corrupt cache should not block a retry
                LOG.warning("cached download probe failed (%s); re-downloading", exc)
        elif cached:
            LOG.info("cache entry present but file missing; re-downloading %s", clip.name)

        stem = existing.stem
        output_template = str(self.downloads_dir / f"{stem}.%(ext)s")
        args = build_ytdlp_args(self.binaries, clip, output_template)
        LOG.info("downloading section %s - %s from %s", ffmpeg_timestamp(clip.start),
                 ffmpeg_timestamp(clip.end), clip.url)
        if self.progress:
            self.progress(f"Downloading {clip.name}", position - 1, total)

        attempts = max(1, int(self.config.get("download.attempts", 4) or 4))
        retry_sleep = max(0.0, float(self.config.get("download.retry_sleep", 2.0) or 0.0))
        rate_limit_sleep = max(0.0, float(self.config.get("download.rate_limit_sleep", 60.0) or 0.0))

        # Only real network fetches reach this point, so pause between sources
        # without slowing down cache hits or local-file runs.
        interval = max(0.0, float(self.config.get("download.clip_interval", 6.0) or 0.0))
        if position > 1 and interval > 0:
            LOG.info("pausing %.0fs before the next source to respect host limits", interval)
            time.sleep(interval)

        last_error: Exception | None = None
        succeeded = False
        for attempt in range(1, attempts + 1):
            try:
                proc = run(args, timeout=1800, check=False)
            except CommandError as exc:
                last_error = exc
                wait = min(retry_sleep * attempt, 10.0)
                LOG.warning("yt-dlp attempt %s/%s failed: %s", attempt, attempts, exc)
                if attempt < attempts and wait > 0:
                    time.sleep(wait)
                continue
            if proc.returncode == 0:
                succeeded = True
                break
            output = "\n".join((proc.stdout or "").splitlines()[-8:] + (proc.stderr or "").splitlines()[-8:])
            last_error = ZeroError(f"yt-dlp exited with {proc.returncode}\n{output}")
            lowered = output.lower()
            LOG.warning("yt-dlp attempt %s/%s failed: %s", attempt, attempts, last_error)
            if any(token in lowered for token in
                   ("private video", "sign in", "login", "copyright", "unavailable", "drm")):
                break
            if "end of file" in lowered or "nothing was encoded" in lowered:
                # The host rejected FFmpeg's range seeks; a sequential read is
                # the polite fallback below.
                break
            rate_limited = "429" in lowered or "too many requests" in lowered
            wait = rate_limit_sleep * attempt if rate_limited else min(retry_sleep * attempt, 10.0)
            if attempt < attempts and wait > 0:
                LOG.warning("waiting %.0fs before retry%s", wait, " (host rate limit)" if rate_limited else "")
                time.sleep(wait)
        if (
            not succeeded
            and clip.url
            and looks_like_media_file(clip.url)
            and bool(self.config.get("download.sequential_fallback", True))
        ):
            LOG.warning("yt-dlp section download failed; reading the section sequentially with FFmpeg")
            target = self.downloads_dir / filename
            try:
                fallback = run(
                    build_ffmpeg_section_args(self.binaries, clip, target),
                    timeout=1800,
                    check=False,
                )
                if fallback.returncode == 0 and target.is_file() and target.stat().st_size > 0:
                    succeeded = True
                    last_error = None
                else:
                    tail = "\n".join((fallback.stderr or "").splitlines()[-8:])
                    last_error = ZeroError(f"sequential FFmpeg fallback failed ({fallback.returncode})\n{tail}")
            except (CommandError, ZeroError) as exc:
                last_error = exc

        if not succeeded:
            raise ZeroError(f"download failed for {clip.name!r}: {last_error}")

        matches = sorted(self.downloads_dir.glob(f"{stem}.*"))
        media_files = [p for p in matches if p.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov"} and p.stat().st_size > 0]
        if not media_files:
            raise ZeroError(f"yt-dlp reported success but produced no media file for {clip.name!r}")
        path = max(media_files, key=lambda p: p.stat().st_mtime)
        if path.suffix.lower() != ".mp4":
            path = self._remux(path, self.downloads_dir / filename)
        media = media_info(self.binaries.ffprobe, path)  # type: ignore[arg-type]
        if not media["has_video"]:
            raise ZeroError(f"downloaded file has no video stream: {path.name}")
        if media["duration"] < expected - 0.75:
            raise ZeroError(
                f"downloaded section is shorter than requested ({media['duration']:.2f}s vs "
                f"{expected:.2f}s); check the source timestamps"
            )
        self._remember(key, clip, path, media)
        if self.progress:
            self.progress(f"Downloaded {clip.name}", position, total)
        LOG.info("downloaded %s (%s)", path.name, media["duration"])
        return SourceResult(
            clip=clip, path=path, trim_start=0.0, trim_end=expected,
            duration=expected, media=media, from_cache=False, origin="download",
        )

    def _remux(self, source: Path, target: Path) -> Path:
        LOG.info("remuxing %s to mp4", source.name)
        run(
            [self.binaries.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
             "-i", str(source), "-c", "copy", "-movflags", "+faststart", str(target)],
            timeout=900,
        )
        return target

    def _remember(self, key: str, clip: Clip, path: Path, media: dict[str, Any]) -> None:
        self.cache[key] = {
            "clip": clip.name,
            "url": clip.url,
            "start": clip.start,
            "end": clip.end,
            "path": str(path),
            "bytes": path.stat().st_size,
            "duration": media.get("duration"),
            "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        write_json(self.cache_path, self.cache)

    def _log_result(self, result: SourceResult, position: int, total: int) -> None:
        source = "cache" if result.from_cache else "download"
        LOG.info(
            "[%s/%s] %s: %s (%s, %.2fs)",
            position, total, result.clip.name, result.path.name, source,
            result.requested_duration,
        )
