"""Subtitle handling: manual captions, SRT/ASS output, and optional Whisper.

No dialogue is invented. Captions come from the operator, from word timings
they supplied, or from a real local ASR run whose output is labelled in the
metadata.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .config import Clip
from .utils import ZeroError, clamp, format_float

LOG = logging.getLogger("zero")

_SRT_TIME = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})")
_SRT_ARROW = re.compile(r"^\s*(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})")


@dataclass
class Caption:
    start: float
    end: float
    text: str
    words: list[dict[str, Any]] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def _parse_srt_clock(value: str) -> float:
    match = _SRT_TIME.search(value)
    if not match:
        raise ValueError(f"invalid SRT timestamp: {value!r}")
    hours, minutes, seconds, millis = match.groups()
    ms = int(millis.ljust(3, "0")[:3])
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + ms / 1000.0


def parse_srt(text: str) -> list[Caption]:
    captions: list[Caption] = []
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip())
    for block in blocks:
        lines = [line.rstrip() for line in block.split("\n")]
        if not lines:
            continue
        arrow_index = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if arrow_index is None:
            continue
        match = _SRT_ARROW.match(lines[arrow_index])
        if not match:
            continue
        start = _parse_srt_clock(match.group(1))
        end = _parse_srt_clock(match.group(2))
        body = "\n".join(lines[arrow_index + 1:]).strip()
        if body and end > start:
            captions.append(Caption(start=start, end=end, text=body))
    return captions


def _srt_clock(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    whole = int(seconds % 60)
    millis = int(round((seconds - int(seconds)) * 1000))
    if millis == 1000:
        whole += 1
        millis = 0
    return f"{hours:02d}:{minutes:02d}:{whole:02d},{millis:03d}"


def to_srt(captions: Iterable[Caption]) -> str:
    blocks = []
    for index, caption in enumerate(captions, start=1):
        blocks.append(
            f"{index}\n{_srt_clock(caption.start)} --> {_srt_clock(caption.end)}\n{caption.text.strip()}"
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def _ass_clock(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    whole = int(seconds % 60)
    centis = int(round((seconds - int(seconds)) * 100))
    if centis == 100:
        whole += 1
        centis = 0
    return f"{hours}:{minutes:02d}:{whole:02d}.{centis:02d}"


def hex_to_ass_color(value: str, alpha: int = 0) -> str:
    text = (value or "#FFFFFF").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) != 6:
        text = "FFFFFF"
    try:
        r, g, b = int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except ValueError:
        r = g = b = 255
    return f"&H{alpha:02X}{b:02X}{g:02X}{r:02X}"


def escape_ass(text: str) -> str:
    value = text.replace("\\", "\\\\").replace("{", r"\{").replace("}", r"\}")
    return value.replace("\r\n", "\n").replace("\n", r"\N")


def estimate_word_timings(text: str, start: float, end: float) -> list[dict[str, Any]]:
    """Distribute a caption's duration by word length (labelled as estimated)."""
    words = [w for w in re.split(r"\s+", text.strip()) if w]
    if not words or end <= start:
        return []
    total_chars = sum(len(w) for w in words) or 1
    span = end - start
    cursor = start
    result = []
    for index, word in enumerate(words):
        share = span * (len(word) / total_chars)
        w_end = end if index == len(words) - 1 else cursor + share
        result.append({"text": word, "start": round(cursor, 3), "end": round(max(cursor + 0.01, w_end), 3)})
        cursor = w_end
    return result


def _karaoke_text(caption: Caption, accent_tag: str = "") -> str:
    words = caption.words or estimate_word_timings(caption.text, caption.start, caption.end)
    if not words:
        return escape_ass(caption.text)
    parts: list[str] = []
    for word in words:
        duration = max(0.01, float(word["end"]) - float(word["start"]))
        centis = max(1, int(round(duration * 100)))
        parts.append(f"{{\\k{centis}}}{escape_ass(str(word['text']))}")
    return " ".join(parts)


def to_ass(
    captions: Iterable[Caption],
    *,
    width: int = 1080,
    height: int = 1920,
    font: str = "Arial",
    font_size: int = 56,
    margin_v: int = 260,
    primary: str = "#FFFFFF",
    secondary: str = "#F5C518",
    outline: str = "#000000",
    highlight_words: bool = True,
) -> str:
    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {int(width)}",
        f"PlayResY: {int(height)}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        (
            f"Style: Zero,{font},{int(font_size)},{hex_to_ass_color(primary)},{hex_to_ass_color(secondary)},"
            f"{hex_to_ass_color(outline)},&H80000000,-1,0,0,0,100,100,0,0,1,4,3,2,70,70,{int(margin_v)},1"
        ),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    events = []
    for caption in captions:
        if caption.end <= caption.start or not caption.text.strip():
            continue
        text = _karaoke_text(caption) if highlight_words else escape_ass(caption.text)
        events.append(
            f"Dialogue: 0,{_ass_clock(caption.start)},{_ass_clock(caption.end)},Zero,,0,0,0,,{text}"
        )
    return "\n".join(header + events) + "\n"


def write_ass(path: str | Path, captions: Iterable[Caption], **style: Any) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(to_ass(captions, **style), encoding="utf-8")
    return target


def write_srt(path: str | Path, captions: Iterable[Caption]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(to_srt(captions), encoding="utf-8")
    return target


def split_caption(caption: Caption, max_chars: int = 34) -> list[Caption]:
    """Split a long caption into readable chunks, distributing time by length."""
    text = caption.text.strip()
    if len(text) <= max_chars:
        return [caption]
    words = text.split()
    chunks: list[list[str]] = []
    current: list[str] = []
    for word in words:
        candidate = " ".join([*current, word])
        if current and len(candidate) > max_chars:
            chunks.append(current)
            current = [word]
        else:
            current.append(word)
    if current:
        chunks.append(current)
    if len(chunks) <= 1:
        return [caption]
    total_chars = sum(len(" ".join(chunk)) for chunk in chunks) or 1
    span = max(0.01, caption.duration)
    cursor = caption.start
    result: list[Caption] = []
    for index, chunk in enumerate(chunks):
        share = span * (len(" ".join(chunk)) / total_chars)
        end = caption.end if index == len(chunks) - 1 else min(caption.end, cursor + share)
        result.append(Caption(cursor, end, " ".join(chunk), []))
        cursor = end
    return result


def captions_from_clip(clip: Clip) -> list[Caption]:
    result = []
    for raw in clip.captions:
        words = raw.get("words") or []
        result.append(Caption(
            start=float(raw["start"]), end=float(raw["end"]),
            text=str(raw["text"]).strip(), words=[dict(w) for w in words],
        ))
    return result


def whisper_available() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("faster_whisper") is not None
    except (ImportError, ValueError):
        return False


def transcribe_with_whisper(
    audio_path: str | Path,
    *,
    model_name: str = "tiny",
    language: str = "",
) -> tuple[list[Caption], dict[str, Any]]:
    """Transcribe locally with faster-whisper. First run downloads the model."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise ZeroError("faster-whisper is not installed") from exc
    LOG.info("loading faster-whisper model %s (CPU int8)", model_name)
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, info = model.transcribe(
        str(audio_path),
        language=(language or None),
        word_timestamps=True,
        vad_filter=True,
        beam_size=1,
    )
    captions: list[Caption] = []
    for segment in segments:
        words = [
            {"text": (word.word or "").strip(), "start": round(float(word.start), 3), "end": round(float(word.end), 3)}
            for word in (segment.words or [])
            if (word.word or "").strip()
        ]
        text = (segment.text or "").strip()
        if text and segment.end > segment.start:
            captions.append(Caption(float(segment.start), float(segment.end), text, words))
    detail = {
        "source": "faster-whisper",
        "model": model_name,
        "language": getattr(info, "language", language or ""),
        "segments": len(captions),
    }
    LOG.info("transcribed %s captions with %s", len(captions), model_name)
    return captions, detail
