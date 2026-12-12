"""Configuration loading, clip validation, and rights/claims guard rails."""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from .fonts import DEFAULT_CANDIDATES
from .utils import ZeroError, clip_filename, parse_timestamp, slugify

LOG = logging.getLogger("zero")

RIGHTS_VALUES = {"owned", "permission", "licensed", "public_domain", "creative_commons"}
PLACEHOLDER_MARKERS = ("AUTHORIZED_VIDEO_URL", "REPLACE_", "YOUR_VIDEO", "EXAMPLE_URL", "<", ">")

DEFAULTS: dict[str, Any] = {
    "project": {"name": "ZERO", "version": "1.0.0", "channel": ""},
    "paths": {
        "downloads": "downloads",
        "work": "processing/work",
        "output_shorts": "output/shorts",
        "output_compilations": "output/compilations",
        "output_metadata": "output/metadata",
        "logs": "logs",
        "assets": "assets",
        "music": "assets/music",
        "fonts": "assets/fonts",
    },
    "video": {
        "width": 1080,
        "height": 1920,
        "fps": 30,
        "codec": "libx264",
        "crf": 20,
        "preset": "medium",
        "pixel_format": "yuv420p",
        "audio_codec": "aac",
        "audio_bitrate": "192k",
        "audio_rate": 48000,
        "audio_channels": 2,
    },
    "crop": {"mode": "center", "position": 0.5},
    "titles": {
        "enabled": True,
        "font_candidates": DEFAULT_CANDIDATES,
        "font_path": "",
        "font_size": 112,
        "min_font_size": 56,
        "line_spacing": 1.08,
        "color": "#FFFFFF",
        "stroke": "#000000",
        "stroke_width": 8,
        "shadow": "#000000",
        "shadow_offset": [6, 8],
        "accent": "#F5C518",
        "chip_text": "#101010",
        "fade_in": 0.35,
        "fade_out": 0.35,
        "margin_top": 220,
        "margin_side": 90,
        "max_width": 900,
    },
    "effects": {"zoom": 0.06, "easing": "ease_in_out", "fade_in": 0.3, "fade_out": 0.3},
    "audio": {
        "normalize": True,
        "loudness_lufs": -14.0,
        "true_peak": -1.5,
        "gameplay_volume": 1.0,
        "music_volume": 0.15,
        "music": "",
        "fade_in": 0.4,
        "fade_out": 0.6,
    },
    "subtitles": {
        "enabled": True,
        "mode": "auto",
        "font": "",
        "font_size": 56,
        "margin_v": 260,
        "highlight_words": True,
        "whisper_model": "tiny",
        "language": "",
        "max_chars": 34,
    },
    "metadata": {
        "hashtags": ["GamingShorts", "Gaming", "Shorts"],
        "editing_disclosure": (
            "Edited with ZERO: vertical crop, title cards, captions and transitions. "
            "Original footage remains the property of its owner."
        ),
        "disclaimer": (
            "Unofficial fan-made edit. Not affiliated with or endorsed by any game publisher. "
            "Verify gameplay features against official sources."
        ),
        "thumbnail_suffix": "",
    },
    "compilation": {"enabled": True, "filename": "GTA6_COMPILATION.mp4", "max_clips": 10},
    "download": {
        "attempts": 4,
        "retry_sleep": 2.0,
        "rate_limit_sleep": 60.0,
        "clip_interval": 6.0,
        "sequential_fallback": True,
    },
    "safety": {
        "require_rights_attestation": True,
        "allow_publish": False,
        "min_free_gb": 2.0,
        "min_clip_seconds": 1.0,
        "max_clip_seconds": 180.0,
    },
    "logging": {"level": "INFO"},
    "tools": {"ffmpeg": "", "ffprobe": "", "ytdlp": ""},
}


def deep_merge(base: Mapping[str, Any], extra: Mapping[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for key, value in base.items():
        merged[key] = deep_merge(value, {}) if isinstance(value, Mapping) else value
    for key, value in extra.items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), Mapping):
            merged[key] = deep_merge(merged[key], value)  # type: ignore[arg-type]
        else:
            merged[key] = value
    return merged


class Config:
    """Dotted-path access to merged configuration, rooted at the project dir."""

    def __init__(self, data: Mapping[str, Any], root: str | os.PathLike[str]) -> None:
        self.data = deep_merge(DEFAULTS, data)
        self.root = Path(root).resolve()

    @classmethod
    def from_defaults(
        cls,
        root: str | os.PathLike[str],
        overrides: Mapping[str, Any] | None = None,
    ) -> "Config":
        return cls(overrides or {}, root)

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, Mapping) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any) -> None:
        node = self.data
        parts = dotted.split(".")
        for part in parts[:-1]:
            if not isinstance(node.get(part), dict):
                node[part] = {}
            node = node[part]
        node[parts[-1]] = value

    def path(self, dotted: str, default: str | None = None) -> Path:
        value = self.get(dotted, default)
        if value is None:
            raise ZeroError(f"missing path setting: {dotted}")
        candidate = Path(os.path.expanduser(str(value)))
        return candidate if candidate.is_absolute() else (self.root / candidate)

    def resolve(self, value: str | os.PathLike[str]) -> Path:
        candidate = Path(os.path.expanduser(str(value)))
        return candidate if candidate.is_absolute() else (self.root / candidate)

    @property
    def width(self) -> int:
        return int(self.get("video.width", 1080))

    @property
    def height(self) -> int:
        return int(self.get("video.height", 1920))

    @property
    def fps(self) -> int:
        return int(self.get("video.fps", 30))


def load_config(path: str | os.PathLike[str]) -> Config:
    target = Path(path)
    if not target.is_file():
        raise ZeroError(f"config file not found: {target}")
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - PyYAML is a required dependency
        raise ZeroError("PyYAML is required to read config.yaml (pip install PyYAML)") from exc
    try:
        data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001 - surface YAML errors clearly
        raise ZeroError(f"could not parse {target}: {exc}") from exc
    if not isinstance(data, dict):
        raise ZeroError(f"{target} must contain a YAML mapping")
    return Config(data, target.parent)


def load_clips(path: str | os.PathLike[str]) -> list[dict[str, Any]]:
    target = Path(path)
    if not target.is_file():
        raise ZeroError(f"clip source file not found: {target}")
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover
        raise ZeroError("PyYAML is required to read clips.yaml (pip install PyYAML)") from exc
    try:
        data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        raise ZeroError(f"could not parse {target}: {exc}") from exc
    if isinstance(data, dict):
        data = data.get("clips")
    if not isinstance(data, list) or not data:
        raise ZeroError(f"{target} must define a non-empty 'clips:' list")
    if not all(isinstance(item, dict) for item in data):
        raise ZeroError(f"every entry in {target} must be a mapping")
    return data


@dataclass
class Clip:
    index: int
    name: str
    title: str
    category: str
    start: float
    end: float
    rights: str
    url: str | None = None
    local_file: Path | None = None
    attribution: str = ""
    creator: str = ""
    source_title: str = ""
    description: str = ""
    hashtags: list[str] = field(default_factory=list)
    thumbnail_text: str = ""
    captions: list[dict[str, Any]] = field(default_factory=list)
    whisper: bool = False
    language: str = ""
    music: Path | None = None
    synthetic: bool = False
    claims: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return round(self.end - self.start, 3)

    @property
    def source_key(self) -> str:
        return self.url or (str(self.local_file) if self.local_file else self.name)

    @property
    def clip_id(self) -> str:
        return f"{self.index:02d}_{slugify(self.name)}"

    @property
    def output_name(self) -> str:
        return clip_filename(self.index, self.name, self.start, self.end, self.source_key)

    @property
    def verified_claims(self) -> list[dict[str, Any]]:
        return [c for c in self.claims if c.get("verified")]

    @property
    def unverified_claims(self) -> list[dict[str, Any]]:
        return [c for c in self.claims if not c.get("verified")]


def _valid_url(url: str) -> tuple[bool, str]:
    if not url or any(marker in url for marker in PLACEHOLDER_MARKERS):
        return False, "URL is a placeholder; replace it with an authorized source"
    if not re.match(r"^https?://[^\s/$.?#].[^\s]*$", url, re.IGNORECASE):
        return False, "URL must start with http:// or https:// and contain no spaces"
    if any(token in url.lower() for token in ("example.com", "example.org", "test.invalid")):
        return False, "URL uses an example/test domain; supply a real authorized source"
    return True, ""


def _normalise_hashtags(value: Any) -> list[str]:
    if value is None:
        return []
    items = value if isinstance(value, (list, tuple)) else str(value).split(",")
    result: list[str] = []
    for item in items:
        tag = re.sub(r"[^\w]", "", str(item).strip().lstrip("#"))
        if tag and tag not in result:
            result.append(tag)
    return result


def validate_clip(
    raw: Mapping[str, Any],
    index: int,
    config: Config,
    *,
    check_files: bool = True,
) -> tuple[Clip | None, list[str], list[str]]:
    """Validate and normalise one clip entry.

    Returns ``(clip, errors, warnings)``. ``clip`` is ``None`` when errors
    make the entry unusable.
    """
    errors: list[str] = []
    warnings: list[str] = []

    name = str(raw.get("name", "") or "").strip()
    if not name:
        errors.append("missing required field: name")
        name = f"clip {index}"

    title = str(raw.get("title", "") or "").strip() or name
    category = str(raw.get("category", "GAMING") or "GAMING").strip().upper()

    url = str(raw.get("url", "") or "").strip()
    local_raw = str(raw.get("local_file", "") or "").strip()
    if url and local_raw:
        errors.append("use either 'url' or 'local_file', not both")
    elif not url and not local_raw:
        errors.append("one of 'url' or 'local_file' is required")
    local_file: Path | None = None
    if url:
        ok, reason = _valid_url(url)
        if not ok:
            errors.append(reason)
    if local_raw:
        local_file = config.resolve(local_raw)
        if check_files and not local_file.is_file():
            errors.append(f"local_file does not exist: {local_file}")

    start = end = 0.0
    time_ok = True
    for label in ("start", "end"):
        if label not in raw:
            errors.append(f"missing required field: {label}")
            time_ok = False
    try:
        start = parse_timestamp(raw.get("start"))
    except (ValueError, TypeError) as exc:
        errors.append(f"start: {exc}")
        time_ok = False
    try:
        end = parse_timestamp(raw.get("end"))
    except (ValueError, TypeError) as exc:
        errors.append(f"end: {exc}")
        time_ok = False
    if time_ok:
        if end <= start:
            errors.append(f"end ({end:g}s) must be greater than start ({start:g}s)")
        else:
            duration = end - start
            minimum = float(config.get("safety.min_clip_seconds", 1.0))
            maximum = float(config.get("safety.max_clip_seconds", 180.0))
            if duration < minimum:
                errors.append(f"clip is {duration:.2f}s; minimum is {minimum:g}s")
            if duration > maximum:
                warnings.append(f"clip is {duration:.1f}s; longer than the {maximum:g}s short-form guideline")

    rights = str(raw.get("rights", "") or "").strip().lower()
    if config.get("safety.require_rights_attestation", True):
        if not rights:
            errors.append("missing 'rights' attestation (owned|permission|licensed|public_domain|creative_commons)")
        elif rights not in RIGHTS_VALUES:
            errors.append(f"invalid rights value {rights!r}; use one of {sorted(RIGHTS_VALUES)}")

    claims: list[dict[str, Any]] = []
    raw_claims = raw.get("claims") or []
    if not isinstance(raw_claims, list):
        errors.append("claims must be a list")
        raw_claims = []
    for claim in raw_claims:
        if not isinstance(claim, Mapping) or not str(claim.get("text", "")).strip():
            errors.append("each claim needs non-empty 'text'")
            continue
        verified = bool(claim.get("verified", False))
        source = str(claim.get("source", "") or "").strip()
        if verified and not source:
            errors.append(f"verified claim needs a 'source': {claim.get('text')!r}")
        claims.append({"text": str(claim["text"]).strip(), "verified": verified, "source": source})

    captions: list[dict[str, Any]] = []
    raw_captions = raw.get("captions") or []
    if raw_captions and not isinstance(raw_captions, list):
        errors.append("captions must be a list of {start, end, text}")
        raw_captions = []
    for caption in raw_captions:
        if not isinstance(caption, Mapping) or not str(caption.get("text", "")).strip():
            errors.append("each caption needs non-empty 'text'")
            continue
        try:
            c_start = parse_timestamp(caption.get("start"))
            c_end = parse_timestamp(caption.get("end"))
        except (ValueError, TypeError) as exc:
            errors.append(f"caption timing: {exc}")
            continue
        if c_end <= c_start:
            errors.append(f"caption {caption.get('text')!r} ends before it starts")
            continue
        words: list[dict[str, Any]] = []
        for word in caption.get("words") or []:
            if not isinstance(word, Mapping):
                continue
            try:
                w_start = parse_timestamp(word.get("start", c_start))
                w_end = parse_timestamp(word.get("end", c_end))
            except (ValueError, TypeError):
                continue
            text = str(word.get("text", "") or "").strip()
            if text and w_end > w_start:
                words.append({"text": text, "start": w_start, "end": w_end})
        captions.append({"start": c_start, "end": c_end, "text": str(caption["text"]).strip(), "words": words})

    music: Path | None = None
    music_raw = str(raw.get("music", "") or "").strip()
    if music_raw:
        music = config.resolve(music_raw)
        if check_files and not music.is_file():
            errors.append(f"music file does not exist: {music}")

    clip = Clip(
        index=index,
        name=name,
        title=title,
        category=category,
        start=round(start, 3),
        end=round(end, 3),
        rights=rights,
        url=url or None,
        local_file=local_file,
        attribution=str(raw.get("attribution", "") or "").strip(),
        creator=str(raw.get("creator", "") or "").strip(),
        source_title=str(raw.get("source_title", "") or "").strip(),
        description=str(raw.get("description", "") or "").strip(),
        hashtags=_normalise_hashtags(raw.get("hashtags")),
        thumbnail_text=str(raw.get("thumbnail_text", "") or "").strip() or title,
        captions=captions,
        whisper=bool(raw.get("whisper", False)),
        language=str(raw.get("language", "") or "").strip(),
        music=music,
        synthetic=bool(raw.get("synthetic", False)),
        claims=claims,
        raw=dict(raw),
    )
    if not url and local_file is not None and not clip.attribution:
        warnings.append("no attribution/creator given for local footage; metadata will say 'supplied by operator'")
    return (clip if not errors else None), errors, warnings


@dataclass
class ClipValidation:
    clips: list[Clip]
    issues: list[dict[str, Any]]

    @property
    def errors(self) -> list[dict[str, Any]]:
        return [issue for issue in self.issues if issue["errors"]]

    @property
    def valid(self) -> bool:
        return not self.errors and bool(self.clips)


def validate_clips(
    raw_clips: Iterable[Mapping[str, Any]],
    config: Config,
    *,
    check_files: bool = True,
) -> ClipValidation:
    clips: list[Clip] = []
    issues: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for index, raw in enumerate(raw_clips, start=1):
        clip, errors, warnings = validate_clip(raw, index, config, check_files=check_files)
        key = str(raw.get("name", "")).strip().lower()
        if key and key in seen:
            errors.append(f"duplicate clip name {raw.get('name')!r} (also entry {seen[key]})")
            clip = None
        elif key:
            seen[key] = index
        if clip is not None and not errors:
            clips.append(clip)
        issues.append({
            "index": index,
            "name": str(raw.get("name", f"clip {index}")),
            "errors": errors,
            "warnings": warnings,
        })
    return ClipValidation(clips=clips, issues=issues)
