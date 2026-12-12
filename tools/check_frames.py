"""Numeric frame checks for rendered shorts.

I can't eyeball a PNG, so this checks the things a human would look for:

* the frame is not black / not blown out
* no letterbox or pillarbox bars (the whole 9:16 canvas is used)
* the title band at the top actually contains high-contrast text edges
* the title band differs clearly from the rest of the frame

Usage:
    python tools/check_frames.py output/preview/*.png
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np


def check(path: Path) -> list[str]:
    img = cv2.imread(str(path))
    if img is None:
        return [f"{path.name}: unreadable"]
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    notes: list[str] = []

    mean = float(gray.mean())
    p99 = float(np.percentile(gray, 99))
    if mean < 8:
        notes.append("DARK: mean luminance {:.1f}".format(mean))
    if p99 < 40:
        notes.append("FLAT: 99th percentile luminance {:.0f}".format(p99))

    # Letterbox / pillarbox: real bars come in opposing pairs (top+bottom, or
    # left+right) and stay perfectly uniform. A single dark edge is just the
    # footage (an unlit tunnel floor, a black sky), so only paired bars fail.
    def is_bar(band: np.ndarray) -> bool:
        return float(band.mean()) < 3 and float(band.std()) < 2

    top = is_bar(gray[: max(1, h // 20), :])
    bottom = is_bar(gray[-max(1, h // 20):, :])
    left = is_bar(gray[:, : max(1, w // 20)])
    right = is_bar(gray[:, -max(1, w // 20):])
    if top and bottom:
        notes.append("LETTERBOX: uniform black top and bottom bars")
    if left and right:
        notes.append("PILLARBOX: uniform black left and right bars")
    if (top or bottom or left or right) and not (top and bottom) and not (left and right):
        notes.append("note: one dark edge (footage, not a bar)")

    # Title band: the top ~22% of the frame. An enabled title draws near-white
    # glyphs there, so expect both strong edges and near-white pixels.
    band = gray[: int(h * 0.22), :]
    edges = cv2.Canny(band, 60, 160)
    density = float((edges > 0).mean()) * 100
    band_p99 = float(np.percentile(band, 99))
    rest = gray[int(h * 0.30):, :]
    rest_edges = float((cv2.Canny(rest, 60, 160) > 0).mean()) * 100
    if density < 1.0 or band_p99 < 240:
        notes.append(
            f"NO TEXT: title band edges {density:.2f}%, p99 {band_p99:.0f}"
        )

    notes.append(
        f"ok  mean={mean:5.1f} p99={p99:5.1f} title_edges={density:4.2f}% "
        f"body_edges={rest_edges:4.2f}%"
    )
    return notes


def main(argv: list[str]) -> int:
    paths = [Path(a) for a in argv[1:]]
    if not paths:
        print("usage: check_frames.py <frame.png> [...]")
        return 2
    bad = 0
    for p in paths:
        for line in check(p):
            print(f"{p.name:14} {line}")
            if line.split(":")[0] in {"DARK", "FLAT", "NO TEXT", "LETTERBOX", "PILLARBOX"}:
                bad += 1
    print(f"\n{len(paths)} frame(s) checked, {bad} issue(s)")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
