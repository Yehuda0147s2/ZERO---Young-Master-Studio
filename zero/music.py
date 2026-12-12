"""Procedural music studio.

Original, sample-free audio generated from oscillators and noise. Nothing is
copied from a recording and no melody is borrowed. The provenance record says
exactly that, because "AI music" claims are worthless without it.
"""

from __future__ import annotations

import json
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

RATE = 48_000

NOTES = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6,
         "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}


def midi_to_freq(note: int) -> float:
    return 440.0 * 2 ** ((note - 69) / 12.0)


def note_freq(name: str, octave: int = 4) -> float:
    base, _, accidental = name.partition("#")
    semitone = NOTES[base] + (1 if accidental else 0)
    return midi_to_freq(12 * (octave + 1) + semitone)


def _adsr(length: int, attack: float, decay: float, sustain: float, release: float) -> np.ndarray:
    env = np.full(length, sustain, dtype=np.float32)
    a = max(1, int(attack * RATE))
    d = max(1, int(decay * RATE))
    r = max(1, int(release * RATE))
    a, d, r = min(a, length), min(d, length), min(r, length)
    env[:a] = np.linspace(0.0, 1.0, a, dtype=np.float32)
    env[a : a + d] = np.linspace(1.0, sustain, d, dtype=np.float32)
    env[-r:] = np.minimum(env[-r:], np.linspace(sustain, 0.0, r, dtype=np.float32))
    return env


@dataclass
class Composition:
    path: str
    duration: float
    bpm: int
    key: str
    bars: int
    style: str
    peak_dbfs: float
    sample_rate: int = RATE
    channels: int = 2
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "duration": self.duration,
            "bpm": self.bpm,
            "key": self.key,
            "bars": self.bars,
            "style": self.style,
            "peak_dbfs": self.peak_dbfs,
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "provenance": self.provenance,
        }


STYLES: dict[str, dict[str, Any]] = {
    # Each entry only changes synthesis parameters; the label is a description
    # of the result, not a claim to reproduce a specific artist or track.
    "cinematic": {"progression": [0, 8, 3, 10], "pad_gain": 0.30, "bass_gain": 0.22,
                  "kick_gain": 0.55, "hat_gain": 0.10, "snare_gain": 0.20, "hat_division": 2},
    "lofi": {"progression": [0, 5, 8, 7], "pad_gain": 0.26, "bass_gain": 0.26,
             "kick_gain": 0.35, "hat_gain": 0.08, "snare_gain": 0.12, "hat_division": 2},
    "driving": {"progression": [0, 3, 8, 10], "pad_gain": 0.18, "bass_gain": 0.30,
                "kick_gain": 0.70, "hat_gain": 0.14, "snare_gain": 0.26, "hat_division": 4},
}


def _pad(freq: float, length: int) -> np.ndarray:
    t = np.arange(length, dtype=np.float32) / RATE
    wave_left = (
        0.55 * np.sin(2 * np.pi * freq * t)
        + 0.22 * np.sin(2 * np.pi * freq * 2 * t + 0.4)
        + 0.12 * np.sin(2 * np.pi * freq * 3 * t + 1.1)
    )
    wave_right = (
        0.55 * np.sin(2 * np.pi * freq * 1.003 * t)
        + 0.22 * np.sin(2 * np.pi * freq * 2.006 * t + 0.9)
        + 0.12 * np.sin(2 * np.pi * freq * 2.997 * t + 0.2)
    )
    env = _adsr(length, 0.35, 0.5, 0.7, 0.9)
    return np.stack([wave_left * env, wave_right * env], axis=1)


def _bass(freq: float, length: int) -> np.ndarray:
    t = np.arange(length, dtype=np.float32) / RATE
    tone = np.sin(2 * np.pi * freq * t) + 0.35 * np.sin(2 * np.pi * freq * 2 * t)
    env = _adsr(length, 0.01, 0.14, 0.55, 0.06)
    mono = tone * env
    return np.stack([mono, mono], axis=1)


def _kick(length: int) -> np.ndarray:
    t = np.arange(length, dtype=np.float32) / RATE
    sweep = np.sin(2 * np.pi * (110 * np.exp(-t * 22) + 42) * t)
    env = np.exp(-t * 9)
    mono = sweep * env
    return np.stack([mono, mono], axis=1)


def _snare(length: int, rng: np.random.Generator) -> np.ndarray:
    t = np.arange(length, dtype=np.float32) / RATE
    noise = rng.standard_normal(length).astype(np.float32)
    noise = noise - np.concatenate([[0.0], noise[:-1]])  # cheap high-pass
    body = np.sin(2 * np.pi * 190 * t) * np.exp(-t * 26)
    mono = (0.7 * noise * np.exp(-t * 24) + 0.5 * body).astype(np.float32)
    return np.stack([mono, mono * 0.92], axis=1)


def _hat(length: int, rng: np.random.Generator) -> np.ndarray:
    t = np.arange(length, dtype=np.float32) / RATE
    noise = rng.standard_normal(length).astype(np.float32)
    noise = np.diff(noise, prepend=0.0)
    mono = noise * np.exp(-t * 90)
    return np.stack([mono, mono * 0.8], axis=1)


def compose(
    out_path: Path | str,
    *,
    bpm: int = 92,
    bars: int = 8,
    key: str = "A",
    mode: str = "minor",
    style: str = "cinematic",
    seed: int = 7,
) -> Composition:
    """Write a stereo WAV and return its measured description."""
    bpm = max(40, min(200, int(bpm)))
    bars = max(1, min(64, int(bars)))
    style_key = style if style in STYLES else "cinematic"
    params = STYLES[style_key]
    rng = np.random.default_rng(seed)

    beat = 60.0 / bpm
    bar_seconds = beat * 4
    total = int(round(bar_seconds * bars * RATE))
    mix = np.zeros((total, 2), dtype=np.float32)

    root = 12 * 5 + NOTES[key[0]] + (1 if "#" in key[:2] else 0)  # octave 5
    if mode == "minor":
        offsets = [0, 2, 3, 5, 7, 8, 10]
    else:
        offsets = [0, 2, 4, 5, 7, 9, 11]
    progression = params["progression"]
    chord_tones = [(0, 2, 4), (0, 2, 4), (1, 3, 5), (0, 2, 4)]

    for bar in range(bars):
        start = int(bar * bar_seconds * RATE)
        length = int(bar_seconds * RATE)
        step = progression[bar % len(progression)]
        triad = chord_tones[bar % 4]
        for tone in triad:
            semitone = root + 12 * (1 if step > 6 else 0) + step + offsets[(tone + step) % 7]
            pad = _pad(midi_to_freq(semitone), length)
            end = min(total, start + length)
            mix[start:end] += params["pad_gain"] * pad[: end - start]

        bass_note = root - 12 + step
        bass = _bass(midi_to_freq(bass_note), int(beat * 2 * RATE))
        for hit in (0, 2):
            offset = start + int(hit * beat * RATE)
            end = min(total, offset + len(bass))
            if end > offset:
                mix[offset:end] += params["bass_gain"] * bass[: end - offset]

        kick = _kick(int(beat * 0.9 * RATE))
        for hit in range(4):
            offset = start + int(hit * beat * RATE)
            end = min(total, offset + len(kick))
            if end > offset:
                mix[offset:end] += params["kick_gain"] * kick[: end - offset]

        hat = _hat(int(beat * 0.4 * RATE), rng)
        division = int(params["hat_division"])
        for hit in range(4 * division):
            offset = start + int(hit * beat / division * RATE)
            end = min(total, offset + len(hat))
            if end > offset:
                mix[offset:end] += params["hat_gain"] * hat[: end - offset]

        if bar % 2 == 1:
            snare = _snare(int(beat * 0.6 * RATE), rng)
            for hit in (1, 3):
                offset = start + int(hit * beat * RATE)
                end = min(total, offset + len(snare))
                if end > offset:
                    mix[offset:end] += params["snare_gain"] * snare[: end - offset]

    # Gentle fade in/out, soft limiter, and a peak target of about -1 dBFS.
    fade = int(0.4 * RATE)
    mix[:fade] *= np.linspace(0, 1, fade, dtype=np.float32)[:, None]
    mix[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)[:, None]
    mix = np.tanh(mix * 1.1)
    peak = float(np.abs(mix).max()) or 1.0
    mix *= (10 ** (-1.0 / 20.0)) / peak

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(mix, -1.0, 1.0) * 32767).astype(np.int16)
    with wave.open(str(target), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(pcm.tobytes())

    peak_after = float(np.abs(pcm).max()) / 32767.0
    composition = Composition(
        path=str(target),
        duration=round(total / RATE, 3),
        bpm=bpm,
        key=f"{key} {mode}",
        bars=bars,
        style=style_key,
        peak_dbfs=round(20 * np.log10(max(peak_after, 1e-9)), 2),
        provenance={
            "origin": "synthesised locally by ZERO Music Studio",
            "samples": "none",
            "license": "owned — generated for this project",
            "copyright_claim": "no third-party recording or composition is used",
            "method": "oscillator pads, sine bass, synthesised drums, seeded noise",
            "seed": seed,
            "style_note": f"'{style_key}' describes synthesis settings, not a specific artist",
        },
    )
    (target.parent / "music_manifest.json").write_text(
        json.dumps(composition.to_dict(), indent=2) + "\n", encoding="utf-8"
    )
    return composition
