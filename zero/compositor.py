"""Burns the rendered character into the final video and proves it is there.

Two responsibilities that belong together:

* :func:`overlay_character` composites the 3D pose sequence onto an encoded
  short and writes a composition manifest describing exactly where the
  character sits and which sprite frame belongs to which timestamp.
* :func:`validate_character_presence` re-reads the *exported* file, crops that
  region at several timestamps, and compares it with the frame the renderer
  says should be there. A video that lost the character in post fails.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .core.media import extract_poster, ffmpeg_path, poster_timestamp, probe


def default_region(width: int, height: int, sprite: tuple[int, int]) -> tuple[int, int, int, int]:
    """Centre the character horizontally, above the caption band."""
    sprite_w, sprite_h = sprite
    x = max(0, (width - sprite_w) // 2)
    y = max(0, int(round(height * 0.83)) - sprite_h)
    return (x, y, sprite_w, sprite_h)


def _link_or_copy(source: Path, target: Path) -> None:
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def _sequence_dir(
    pose_paths: list[str], total_frames: int, work: Path
) -> tuple[Path, str]:
    """Materialise a frame sequence of exactly ``total_frames`` images."""
    sequence = work / "sequence"
    sequence.mkdir(parents=True, exist_ok=True)
    for index in range(total_frames):
        source = Path(pose_paths[index % len(pose_paths)])
        _link_or_copy(source, sequence / f"frame_{index:05d}.png")
    return sequence, str(sequence / "frame_%05d.png")


def overlay_character(
    video: Path | str,
    sprite_dir: Path | str,
    out_path: Path | str,
    *,
    fps: int = 30,
    # Near-transparent second-generation encode: the source short was already
    # encoded once (CRF 18), so this final pass must not compound the loss.
    crf: int = 16,
    preset: str = "medium",
    region: tuple[int, int, int, int] | None = None,
    audio_bitrate: str = "copy",
) -> dict[str, Any]:
    """Composite the character onto ``video`` and return a composition manifest.

    Audio is stream-copied by default (``audio_bitrate="copy"``): the overlay
    changes only video, so re-encoding AAC would be pure generation loss.
    Pass a bitrate like ``"192k"`` to re-encode instead.
    """
    source = Path(video)
    sprite_root = Path(sprite_dir)
    manifest_path = sprite_root / "character.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"character manifest missing: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    pose_paths = [p for p in manifest.get("frame_paths") or [] if Path(p).is_file()]
    if not pose_paths:
        raise FileNotFoundError(f"no pose frames in {sprite_root}")

    info = probe(source)
    if not info["ok"] or not info["has_video"]:
        raise ValueError(f"cannot overlay onto unreadable video: {source}")
    duration = float(info["duration"])
    if duration <= 0:
        raise ValueError("source video has no duration")
    width, height = int(info["width"]), int(info["height"])
    sprite_w = int(manifest["width"])
    sprite_h = int(manifest["height"])
    x, y, w, h = region or default_region(width, height, (sprite_w, sprite_h))
    w = min(w, width - x)
    h = min(h, height - y)

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    total_frames = max(1, int(round(duration * fps)))

    with tempfile.TemporaryDirectory(prefix="zero-overlay-") as tmp:
        work = Path(tmp)
        sequence, pattern = _sequence_dir(pose_paths, total_frames, work)
        audio_args = (["-c:a", "copy"] if audio_bitrate == "copy"
                      else ["-c:a", "aac", "-b:a", audio_bitrate])
        cmd = [
            ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(source),
            "-framerate", str(fps), "-i", pattern,
            "-filter_complex",
            f"[1:v]scale={w}:{h}:flags=lanczos[ch];"
            f"[0:v][ch]overlay={x}:{y}:shortest=1:format=auto,format=yuv420p[v]",
            "-map", "[v]", "-map", "0:a?",
            "-r", str(fps),
            "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
            *audio_args,
            "-movflags", "+faststart",
            str(target),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if proc.returncode != 0:
            raise RuntimeError(
                "ffmpeg overlay failed: " + (proc.stderr or "unknown error").strip().splitlines()[-1]
            )
        del sequence

    # Poster from the FINAL composite (character included), best-effort.
    poster_path: str | None = None
    try:
        poster = extract_poster(
            target, target.with_name(target.stem + ".poster.png"),
            timestamp=poster_timestamp(duration))
        poster_path = str(poster)
    except Exception:  # noqa: BLE001 - poster is decoration, video is the deliverable
        poster_path = None

    composition = {
        "output": str(target),
        "source": str(source),
        "fps": fps,
        "crf": crf,
        "preset": preset,
        "audio": audio_bitrate,
        "region": [x, y, w, h],
        "sprite_dir": str(sprite_root),
        "sprite_frames": len(pose_paths),
        "sprite_size": [sprite_w, sprite_h],
        "total_frames": total_frames,
        "duration": round(duration, 3),
        "poster_frame": poster_path,
    }
    write_composition(target.parent / "character_overlay.json", composition)

    # Persist the caption sidecar next to the final exported video so it travels
    # with the composite when the source short already carries one.
    sidecar_out: str | None = None
    source_sidecar = source.with_suffix(".srt")
    if source_sidecar.is_file():
        try:
            sidecar_target = target.with_suffix(".srt")
            shutil.copy2(source_sidecar, sidecar_target)
            sidecar_out = str(sidecar_target)
            composition["sidecar_srt"] = sidecar_out
        except OSError:
            pass
    return composition


def write_composition(path: Path | str, data: dict[str, Any]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return target


def read_composition(video: Path | str) -> dict[str, Any]:
    """Find the composition manifest next to a rendered video."""
    path = Path(video)
    candidate = path.parent / "character_overlay.json"
    if not candidate.is_file():
        raise FileNotFoundError(f"no character composition manifest near {path}")
    data = json.loads(candidate.read_text(encoding="utf-8"))
    if Path(data.get("output", "")).name != path.name:
        raise FileNotFoundError(f"{candidate} describes a different output")
    return data


def extract_region(
    video: Path | str, timestamp: float, region: tuple[int, int, int, int]
) -> np.ndarray:
    """Read one frame, crop the region, return it as HxWx3 uint8."""
    x, y, w, h = region
    cmd = [
        ffmpeg_path(), "-hide_banner", "-loglevel", "error",
        "-ss", f"{max(0.0, timestamp):.3f}", "-i", str(video),
        "-frames:v", "1",
        "-vf", f"crop={w}:{h}:{x}:{y}",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg frame extraction failed")
    expected = w * h * 3
    if len(proc.stdout) < expected:
        raise RuntimeError("ffmpeg returned a short frame")
    return np.frombuffer(proc.stdout[:expected], dtype=np.uint8).reshape((h, w, 3))


def _expected_frame(manifest: dict[str, Any], timestamp: float, size: tuple[int, int]) -> np.ndarray:
    frames = int(manifest["frames"])
    fps = 30.0
    index = int(round(timestamp * fps)) % frames
    paths = manifest["frame_paths"]
    with Image.open(paths[index]) as image:
        rgba = image.convert("RGBA")
        if rgba.size != size:
            rgba = rgba.resize(size, Image.Resampling.LANCZOS)
        return np.asarray(rgba, dtype=np.uint8)


def validate_character_presence(
    video: Path | str,
    *,
    samples: int = 6,
    tolerance: int = 30,
    threshold: float = 0.55,
) -> dict[str, Any]:
    """Verify the character is visible in the exported video.

    For each sample timestamp the exported frame is cropped to the recorded
    region and compared pixel-for-pixel with the pose the renderer produced for
    that instant. ``match`` is the fraction of character pixels whose colour is
    within ``tolerance`` per channel.
    """
    composition = read_composition(video)
    manifest = json.loads(
        (Path(composition["sprite_dir"]) / "character.json").read_text(encoding="utf-8")
    )
    region = tuple(int(v) for v in composition["region"])  # type: ignore[assignment]
    duration = float(composition["duration"])
    count = max(1, samples)
    timestamps = [
        round(min(duration - 0.05, max(0.05, duration * (i + 0.5) / count)), 3)
        for i in range(count)
    ]
    results: list[dict[str, Any]] = []
    for timestamp in timestamps:
        actual = extract_region(video, timestamp, region)
        expected = _expected_frame(manifest, timestamp, (actual.shape[1], actual.shape[0]))
        mask = expected[..., 3] > 64
        if not mask.any():
            results.append({"timestamp": timestamp, "match": 0.0, "pixels": 0, "ok": False})
            continue
        delta = np.abs(
            actual[mask].astype(np.int16) - expected[..., :3][mask].astype(np.int16)
        )
        match = float((delta <= tolerance).all(axis=1).mean())
        results.append(
            {
                "timestamp": timestamp,
                "match": round(match, 4),
                "pixels": int(mask.sum()),
                "ok": match >= threshold,
            }
        )
    scores = [r["match"] for r in results if r["pixels"]]
    average = round(float(np.mean(scores)), 4) if scores else 0.0
    worst = round(float(np.min(scores)), 4) if scores else 0.0
    return {
        "video": str(video),
        "samples": results,
        "average_match": average,
        "worst_match": worst,
        "threshold": threshold,
        "passed": bool(scores) and worst >= threshold,
        "verdict": "PASS" if bool(scores) and worst >= threshold else "FAIL",
        "method": "pixel comparison against the regenerated 3D pose at each timestamp",
    }
