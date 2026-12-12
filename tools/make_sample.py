#!/usr/bin/env python3
"""Generate synthetic, locally-owned footage and music for the offline demo.

Nothing here depicts a commercial game. The clip is FFmpeg's testsrc2 pattern,
which gives the pipeline real motion, colour and audio to crop and mix.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from processing.config import Config  # noqa: E402
from processing.environment import detect_binaries  # noqa: E402
from processing.utils import ensure_dir, human_bytes, media_info, run  # noqa: E402


def main() -> int:
    config = Config.from_defaults(ROOT)
    binaries = detect_binaries(config)
    if not binaries.media_ready:
        print("FFmpeg/FFprobe not found. Install them and retry.", file=sys.stderr)
        return 2

    sample_dir = ensure_dir(ROOT / "assets" / "sample")
    music_dir = ensure_dir(ROOT / "assets" / "music")
    video = sample_dir / "synthetic_gameplay.mp4"
    music = music_dir / "synthetic_bed.wav"

    print("generating synthetic video (1280x720, 30 fps, 8 s, with audio)…")
    run([
        str(binaries.ffmpeg), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=8",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=8",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
        "-shortest", "-movflags", "+faststart", str(video),
    ], timeout=300)

    print("generating synthetic music bed (locally synthesized, 8 s)…")
    run([
        str(binaries.ffmpeg), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=8",
        "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000:duration=8",
        "-filter_complex",
        "[0:a][1:a]amix=inputs=2,tremolo=f=3.0:d=0.25,volume=0.35,"
        "afade=t=in:st=0:d=0.5,afade=t=out:st=7.2:d=0.8[a]",
        "-map", "[a]", "-c:a", "pcm_s16le", str(music),
    ], timeout=120)

    for path in (video, music):
        info = media_info(str(binaries.ffprobe), path)
        print(
            f"  {path.relative_to(ROOT)}  {human_bytes(info['size_bytes'])}  "
            f"{info['duration']:.2f}s  {info['width']}x{info['height']}  "
            f"v={info['video_codec'] or '-'} a={info['audio_codec'] or '-'}"
        )
    print("\nSample assets ready. Run:")
    print("  python main.py --config config.sample.yaml --clips sources/clips.sample.yaml --all")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
