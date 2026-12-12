"""Compilation: verify compatibility, concat in order, verify the result."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from . import __version__
from .config import Config
from .editor import EditedResult, video_encoder_args
from .environment import Binaries
from .utils import (
    CommandError,
    ZeroError,
    atomic_replace,
    ensure_dir,
    human_bytes,
    media_info,
    read_json,
    run,
    run_with_progress,
    write_json,
)

LOG = logging.getLogger("zero")


@dataclass
class CompiledResult:
    path: Path
    media: dict[str, Any]
    results: list[EditedResult]
    reused: bool = False
    normalized: int = 0
    warnings: list[str] = field(default_factory=list)


def concat_line(path: Path) -> str:
    text = path.resolve().as_posix().replace("'", "'\\''")
    return f"file '{text}'"


def write_concat_file(path: Path, files: Iterable[Path]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(concat_line(p) for p in files) + "\n", encoding="utf-8")
    return path


class Compiler:
    def __init__(
        self,
        config: Config,
        binaries: Binaries,
        *,
        force: bool = False,
        progress: Callable[[str, float], None] | None = None,
    ) -> None:
        self.config = config
        self.binaries = binaries
        self.force = force
        self.progress = progress
        self.work = ensure_dir(config.path("paths.work") / "compile")
        self.output_dir = ensure_dir(config.path("paths.output_compilations"))

    def compile(self, results: list[EditedResult]) -> CompiledResult:
        if not results:
            raise ZeroError("no processed clips to compile")
        max_clips = int(self.config.get("compilation.max_clips", 0) or 0)
        warnings: list[str] = []
        if max_clips and len(results) > max_clips:
            warnings.append(
                f"compilation includes {len(results)} clips but compilation.max_clips is {max_clips}; "
                "all clips were kept to preserve the configured sequence"
            )
            LOG.warning(warnings[-1])

        filename = str(self.config.get("compilation.filename", "GTA6_COMPILATION.mp4") or "GTA6_COMPILATION.mp4")
        if not filename.lower().endswith(".mp4"):
            filename += ".mp4"
        output = self.output_dir / filename
        sidecar = output.with_name(output.stem + "_compile.json")
        compile_hash = self._compile_hash(results, filename, warnings)

        if not self.force and output.is_file():
            previous = read_json(sidecar, {}) or {}
            if previous.get("compile_hash") == compile_hash:
                try:
                    media = media_info(self.binaries.ffprobe, output)  # type: ignore[arg-type]
                    if self._output_ok(media, results, warnings):
                        LOG.info("reusing compilation %s (hash match)", output.name)
                        return CompiledResult(output, media, results, reused=True, warnings=warnings)
                except Exception as exc:  # noqa: BLE001
                    LOG.warning("existing compilation is unreadable (%s); rebuilding", exc)

        LOG.info("compiling %s clip(s) into %s", len(results), output.name)
        if self.progress:
            self.progress("Compiling", 0.0)
        normalized = 0
        prepared: list[Path] = []
        for index, result in enumerate(results, start=1):
            prepared.append(self._normalise_if_needed(result, index))
            if self.progress:
                self.progress("Compiling", index / max(1, len(results)) * 45)
        normalized = sum(1 for result, path in zip(results, prepared) if path != result.path)

        concat_file = write_concat_file(self.work / "concat.txt", prepared)
        temp = self.work / ("compilation.tmp" + output.suffix)
        expected = sum(float(result.media.get("duration", result.duration)) for result in results)
        copy_ok = self._concat_copy(concat_file, temp, expected)
        if not copy_ok:
            LOG.warning("stream-copy concat failed verification; re-encoding the sequence")
            warnings.append("stream-copy concat failed verification; compilation was re-encoded")
            self._concat_filter(prepared, temp, expected)
        if self.progress:
            self.progress("Compiling", 90.0)

        media = media_info(self.binaries.ffprobe, temp)  # type: ignore[arg-type]
        if not self._output_ok(media, results, warnings, strict=True):
            raise ZeroError(
                f"compilation verification failed: {media['width']}x{media['height']}, "
                f"{media['duration']:.2f}s vs expected {expected:.2f}s"
            )
        final = atomic_replace(temp, output)
        write_json(sidecar, {
            "compile_hash": compile_hash,
            "output": str(final),
            "clips": [str(result.path) for result in results],
            "prepared": [str(path) for path in prepared],
            "media": media,
            "warnings": warnings,
            "created_by": f"ZERO {__version__}",
        })
        if self.progress:
            self.progress("Compiled", 100.0)
        LOG.info("compilation ready: %s (%s, %.2fs)", final, human_bytes(final.stat().st_size),
                 float(media.get("duration", 0)))
        return CompiledResult(final, media, results, reused=False,
                              normalized=normalized, warnings=warnings)

    # ----------------------------------------------------------------- helpers
    def _target(self) -> tuple[int, int, int, str]:
        return (
            self.config.width, self.config.height, self.config.fps,
            str(self.config.get("video.audio_codec", "aac")),
        )

    def _needs_normalise(self, media: dict[str, Any]) -> bool:
        width, height, fps, audio_codec = self._target()
        return (
            int(media.get("width", 0)) != width
            or int(media.get("height", 0)) != height
            or abs(float(media.get("fps", 0)) - fps) > 0.05
            or str(media.get("video_codec", "")) != "h264"
            or (media.get("has_audio") and str(media.get("audio_codec", "")) != audio_codec)
            or not media.get("has_audio")
        )

    def _normalise_if_needed(self, result: EditedResult, index: int) -> Path:
        media = media_info(self.binaries.ffprobe, result.path)  # type: ignore[arg-type]
        if not self._needs_normalise(media):
            return result.path
        target = self.work / f"normalised_{index:02d}.mp4"
        width, height, fps, audio_codec = self._target()
        args = [
            self.binaries.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(result.path),
        ]
        if not media.get("has_audio"):
            args += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
        args += [
            "-vf", (
                f"fps={fps},scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p"
            ),
            *video_encoder_args(self.config),
            "-pix_fmt", "yuv420p", "-r", str(fps),
        ]
        if media.get("has_audio"):
            args += ["-c:a", audio_codec, "-b:a", "192k", "-ar", "48000", "-ac", "2"]
        else:
            args += [
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:a", audio_codec, "-b:a", "192k", "-ar", "48000", "-ac", "2",
                "-shortest",
            ]
        args += [str(target)]
        run(args, timeout=1800)
        return target

    def _concat_copy(self, concat_file: Path, temp: Path, expected: float) -> bool:
        try:
            run([
                self.binaries.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "concat", "-safe", "0", "-i", str(concat_file),
                "-c", "copy", "-movflags", "+faststart", str(temp),
            ], timeout=1800)
            media = media_info(self.binaries.ffprobe, temp)  # type: ignore[arg-type]
            return (
                media.get("has_video", False)
                and media.get("has_audio", False)
                and abs(float(media.get("duration", 0)) - expected) <= max(2.0, expected * 0.02)
            )
        except (CommandError, ZeroError) as exc:
            LOG.warning("concat copy failed: %s", exc)
            return False

    def _concat_filter(self, prepared: list[Path], temp: Path, expected: float) -> None:
        args = [self.binaries.ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
        for path in prepared:
            args += ["-i", str(path)]
        width, height, fps, audio_codec = self._target()
        streams = []
        for index, _ in enumerate(prepared):
            streams.append(f"[{index}:v]fps={fps},scale={width}:{height},setsar=1,format=yuv420p[v{index}]")
        for index, _ in enumerate(prepared):
            streams.append(f"[{index}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a{index}]")
        concat_inputs = "".join(f"[v{i}][a{i}]" for i in range(len(prepared)))
        streams.append(f"{concat_inputs}concat=n={len(prepared)}:v=1:a=1[vout][aout]")
        args += [
            "-filter_complex", ";".join(streams),
            "-map", "[vout]", "-map", "[aout]",
            *video_encoder_args(self.config),
            "-pix_fmt", "yuv420p", "-r", str(fps),
            "-c:a", audio_codec, "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", str(temp),
        ]
        run(args, timeout=2700)

    def _output_ok(self, media: dict[str, Any], results: list[EditedResult],
                   warnings: list[str], *, strict: bool = False) -> bool:
        width, height, _, _ = self._target()
        expected = sum(float(result.media.get("duration", result.duration)) for result in results)
        tolerance = max(2.0, expected * 0.02)
        ok = (
            media.get("has_video", False)
            and media.get("has_audio", False)
            and int(media.get("width", 0)) == width
            and int(media.get("height", 0)) == height
            and abs(float(media.get("duration", 0)) - expected) <= tolerance
        )
        if not ok and warnings is not None and not strict:
            warnings.append(
                f"compilation duration {media.get('duration')}s differs from expected {expected:.2f}s"
            )
        return ok

    def _compile_hash(self, results: list[EditedResult], filename: str, warnings: list[str]) -> str:
        payload = {
            "version": __version__,
            "filename": filename,
            "video": self.config.get("video"),
            "warnings": warnings,
            "clips": [
                [str(result.path), result.path.stat().st_size if result.path.exists() else 0,
                 round(result.path.stat().st_mtime, 3) if result.path.exists() else 0]
                for result in results
            ],
        }
        return hashlib.sha1(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()
