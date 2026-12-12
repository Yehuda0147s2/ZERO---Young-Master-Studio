"""Draft metadata generation.

Everything is exported as a draft. No publishing API is called. Claims are
split into verified/unverified, and unverified claims are never repeated as
facts in the public description.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from . import PROJECT_NAME, __version__
from .config import Clip, Config
from .editor import EditedResult
from .utils import iso_now, write_json


def _combine_hashtags(clip: Clip, config: Config) -> list[str]:
    tags: list[str] = []
    for tag in [*clip.hashtags, *(config.get("metadata.hashtags", []) or [])]:
        clean = str(tag).strip().lstrip("#")
        if clean and clean.lower() not in {t.lower() for t in tags}:
            tags.append(clean)
    return tags


def _attribution(clip: Clip) -> str:
    if clip.attribution:
        return clip.attribution
    if clip.synthetic:
        return "Synthetic test footage generated locally with FFmpeg; it does not depict a commercial game."
    if clip.source_title:
        return clip.source_title
    return "Footage supplied by the operator; see the source and rights fields."


def build_short_metadata(result: EditedResult, config: Config) -> dict[str, Any]:
    clip = result.clip
    hashtags = _combine_hashtags(clip, config)
    disclaimer = str(config.get("metadata.disclaimer", "") or "").strip()
    disclosure = str(config.get("metadata.editing_disclosure", "") or "").strip()
    attribution = _attribution(clip)

    description_lines: list[str] = []
    if clip.description:
        description_lines.append(clip.description.strip())
    source_line = f"Footage: {attribution}"
    if clip.creator:
        source_line += f" — {clip.creator}"
    description_lines.append(source_line)
    if clip.source_title and clip.source_title not in attribution:
        description_lines.append(f"Source: {clip.source_title}")
    if clip.verified_claims:
        description_lines.append("Verified notes:")
        description_lines.extend(f"- {claim['text']} ({claim['source']})" for claim in clip.verified_claims)
    if clip.synthetic:
        description_lines.append(
            "Synthetic test clip generated for pipeline verification. It does not depict GTA 6 "
            "or any commercial game."
        )
    if disclaimer:
        description_lines.append(disclaimer)
    if disclosure:
        description_lines.append(disclosure)
    if hashtags:
        description_lines.append(" ".join(f"#{tag}" for tag in hashtags))

    source: dict[str, Any] = {
        "url": clip.url,
        "local_file": str(clip.local_file) if clip.local_file else None,
        "source_title": clip.source_title,
        "creator": clip.creator,
        "attribution": attribution,
        "rights_attestation": clip.rights,
        "synthetic": clip.synthetic,
    }
    claims = {
        "verified": [
            {"text": claim["text"], "source": claim["source"]}
            for claim in clip.verified_claims
        ],
        "unverified": [
            {"text": claim["text"], "status": "unverified",
             "note": "Not verified and not used as a factual claim in the description."}
            for claim in clip.unverified_claims
        ],
        "verification_policy": (
            "Operator-supplied claims are only treated as verified when a source is provided. "
            "ZERO does not research or certify game features automatically."
        ),
    }

    return {
        "title": clip.title,
        "description": "\n\n".join(line for line in description_lines if line),
        "hashtags": hashtags,
        "hashtags_text": " ".join(f"#{tag}" for tag in hashtags),
        "category": clip.category,
        "thumbnail_text": clip.thumbnail_text,
        "source": source,
        "claims": claims,
        "video": {
            "file": str(result.path),
            "filename": result.path.name,
            "duration": round(float(result.media.get("duration", result.duration)), 3),
            "width": result.media.get("width"),
            "height": result.media.get("height"),
            "fps": result.media.get("fps"),
            "video_codec": result.media.get("video_codec"),
            "audio_codec": result.media.get("audio_codec"),
            "size_bytes": result.media.get("size_bytes"),
        },
        "edit": {
            "crop_mode": result.crop.mode,
            "crop_position": round(result.crop.position, 4),
            "crop_detail": result.crop.detail,
            "captions": result.captions_source,
            "reused_render": result.reused,
            "warnings": result.warnings,
        },
        "publishing": {
            "status": "draft",
            "auto_publish": False,
            "note": "Draft only. A human must review rights, claims and platform rules before publishing.",
        },
        "generated_at": iso_now(),
        "pipeline": {"name": PROJECT_NAME, "version": __version__},
    }


def build_compilation_metadata(
    path: Path,
    media: dict[str, Any],
    results: Iterable[EditedResult],
    config: Config,
    *,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    results = list(results)
    titles = [result.clip.title for result in results]
    sources = []
    for result in results:
        clip = result.clip
        sources.append({
            "title": clip.title,
            "creator": clip.creator,
            "attribution": _attribution(clip),
            "rights_attestation": clip.rights,
            "url": clip.url,
            "synthetic": clip.synthetic,
        })
    hashtags = []
    for result in results:
        hashtags.extend(_combine_hashtags(result.clip, config))
    deduped: list[str] = []
    for tag in hashtags:
        if tag.lower() not in {t.lower() for t in deduped}:
            deduped.append(tag)
    disclaimer = str(config.get("metadata.disclaimer", "") or "").strip()
    disclosure = str(config.get("metadata.editing_disclosure", "") or "").strip()
    description = "\n\n".join(filter(None, [
        f"{len(results)} vertical shorts compiled in sequence: " + " / ".join(titles),
        "Sources: " + "; ".join(
            f"{item['title']} — {item['attribution']}" for item in sources
        ),
        disclaimer,
        disclosure,
        " ".join(f"#{tag}" for tag in deduped),
    ]))
    return {
        "title": f"{config.get('project.name', PROJECT_NAME)} Compilation",
        "description": description,
        "hashtags": deduped,
        "hashtags_text": " ".join(f"#{tag}" for tag in deduped),
        "clips": sources,
        "video": {
            "file": str(path),
            "filename": path.name,
            "duration": media.get("duration"),
            "width": media.get("width"),
            "height": media.get("height"),
            "fps": media.get("fps"),
            "video_codec": media.get("video_codec"),
            "audio_codec": media.get("audio_codec"),
            "size_bytes": media.get("size_bytes"),
        },
        "warnings": warnings or [],
        "publishing": {
            "status": "draft",
            "auto_publish": False,
            "note": "Draft only. Human review and explicit approval are required before publishing.",
        },
        "generated_at": iso_now(),
        "pipeline": {"name": PROJECT_NAME, "version": __version__},
    }


def write_short_metadata(directory: Path, result: EditedResult, config: Config) -> Path:
    payload = build_short_metadata(result, config)
    return write_json(directory / f"{result.path.stem}.json", payload)


def write_compilation_metadata(
    directory: Path,
    path: Path,
    media: dict[str, Any],
    results: Iterable[EditedResult],
    config: Config,
    *,
    warnings: list[str] | None = None,
) -> Path:
    payload = build_compilation_metadata(path, media, results, config, warnings=warnings)
    return write_json(directory / f"{path.stem}.json", payload)
