"""Structured video scripts: Hook → Lock-in → Body → Rehook → … → CTA.

A script is data supplied by the user — ZERO never invents the words. This
module validates the section structure, carries the per-role voice direction
used at synthesis time, and assembles per-section heard captions into one
timeline with section boundaries (which drive the template cards).

Section roles, in canonical order::

    hook → lockin → body → rehook → body → rehook → [body] → closing → cta

``body`` and ``rehook`` may repeat; every other role appears at most once.
Optional sections may be omitted entirely.
"""

from __future__ import annotations

import re
from typing import Any

from .errors import ValidationError

SECTION_ROLES = ("hook", "lockin", "body", "rehook", "closing", "cta")
CARD_ROLES = ("hook", "lockin", "rehook", "closing", "cta")

# Per-role delivery direction applied at TTS time (Phase A voice direction):
# rate_offset is added to the caller's base SAPI rate, gap_after is the pause
# inserted after the section in the assembled narration, gain_db is applied
# per section during assembly. These shape pacing; they never change words.
ROLE_PROFILES: dict[str, dict[str, float]] = {
    "hook":    {"rate_offset": 1.0, "gap_after": 0.45, "gain_db": 1.0},
    "lockin":  {"rate_offset": 0.0, "gap_after": 0.35, "gain_db": 0.0},
    "body":    {"rate_offset": 0.0, "gap_after": 0.30, "gain_db": 0.0},
    "rehook":  {"rate_offset": 1.0, "gap_after": 0.40, "gain_db": 1.5},
    "closing": {"rate_offset": -0.5, "gap_after": 0.40, "gain_db": 0.0},
    "cta":     {"rate_offset": -1.0, "gap_after": 0.0, "gain_db": 0.0},
}

# Words per second at a neutral speaking rate; only used for estimates and
# for proportional fallback captions when transcription is unavailable.
WORDS_PER_SECOND = 2.5

_STOPWORDS = {
    "the", "a", "an", "and", "or", "to", "of", "in", "on", "for", "with",
    "your", "you", "this", "that", "it", "is", "are", "be", "how", "what",
}


def role_profile(role: str) -> dict[str, float]:
    return dict(ROLE_PROFILES.get(role, ROLE_PROFILES["body"]))


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", (text or "").lower())


def estimate_duration(text: str) -> float:
    count = len(_words(text))
    return round(count / WORDS_PER_SECOND, 3) if count else 0.0


def normalize_script(data: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalise a user-supplied structured script.

    Returns ``{"template": str, "sections": [...], "warnings": [...]}``.
    Raises ``ValidationError`` on structural problems. Narration text is the
    caller's own — placeholders like ``[add narration]`` are rejected here so
    they can never reach the spoken track.
    """
    if not isinstance(data, dict):
        raise ValidationError("script must be a JSON object with a 'sections' list")
    raw_sections = data.get("sections")
    if not isinstance(raw_sections, list) or not (2 <= len(raw_sections) <= 12):
        raise ValidationError("script needs between 2 and 12 sections")

    sections: list[dict[str, Any]] = []
    warnings: list[str] = []
    seen_single: set[str] = set()
    body_count = 0
    for index, raw in enumerate(raw_sections):
        if not isinstance(raw, dict):
            raise ValidationError(f"script section {index + 1} must be an object")
        role = str(raw.get("role") or "").strip().lower()
        if role not in SECTION_ROLES:
            raise ValidationError(
                f"script section {index + 1} has unknown role {role!r}; "
                f"choose from {SECTION_ROLES}")
        narration = str(raw.get("narration") or "").strip()
        if not narration:
            raise ValidationError(f"script section {index + 1} ({role}) needs narration text")
        if narration.startswith("["):
            raise ValidationError(
                f"script section {index + 1} ({role}) narration is a placeholder; "
                "ZERO will not speak placeholder text — supply your own words")
        onscreen = str(raw.get("onscreen") or "").strip()
        if not onscreen:
            onscreen = narration.split(".")[0].strip()[:90]
        section: dict[str, Any] = {
            "role": role,
            "narration": narration,
            "onscreen": onscreen[:140],
            "optional": bool(raw.get("optional", False)),
            "words": len(_words(narration)),
            "estimated_duration": estimate_duration(narration),
        }
        if role == "body":
            body_count += 1
            section["block"] = int(raw.get("block") or body_count)
        elif role == "rehook":
            pass  # canonical template has Rehook 1 and Rehook 2: repeats allowed
        elif role not in seen_single:
            seen_single.add(role)
        else:
            raise ValidationError(f"role {role!r} may appear only once in a script")
        lead_magnet = raw.get("lead_magnet")
        if lead_magnet is not None:
            if role != "cta":
                raise ValidationError("lead_magnet is only allowed on the cta section")
            section["lead_magnet"] = _normalize_lead_magnet(lead_magnet, warnings)
        sections.append(section)

    _validate_order(sections)
    warnings.extend(_alignment_warnings(sections))
    return {
        "template": str(data.get("template") or "hook_lockin_v1"),
        "sections": sections,
        "warnings": warnings,
    }


def _normalize_lead_magnet(raw: Any, warnings: list[str]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValidationError("lead_magnet must be an object with at least an 'offer'")
    offer = str(raw.get("offer") or "").strip()
    if not offer:
        raise ValidationError("lead_magnet.offer is required (name the free thing you offer)")
    url = str(raw.get("url") or "").strip()
    if not url:
        url = "[add your link]"
        warnings.append("lead_magnet has no url; the CTA card shows '[add your link]'")
    return {
        "offer": offer[:140],
        "keyword": str(raw.get("keyword") or "").strip().upper()[:24],
        "url": url[:160],
    }


def _validate_order(sections: list[dict[str, Any]]) -> None:
    roles = [s["role"] for s in sections]
    if roles[0] != "hook":
        raise ValidationError("the first section must be the hook")
    if "lockin" in roles and roles.index("lockin") != 1:
        raise ValidationError("the lockin section must come second, right after the hook")
    if "body" not in roles:
        raise ValidationError("a script needs at least one body section")
    for role in ("closing", "cta"):
        if role in roles and roles.index(role) != len(roles) - 1 and role == "cta":
            raise ValidationError("the cta section must be last")
    if "closing" in roles and "cta" in roles and roles.index("closing") != roles.index("cta") - 1:
        raise ValidationError("closing must come immediately before the cta")
    if "closing" in roles and roles.index("closing") < roles.index("body"):
        raise ValidationError("closing comes after the body sections")


def _alignment_warnings(sections: list[dict[str, Any]]) -> list[str]:
    """Warn when the CTA offer does not echo the hook promise (your words)."""
    warnings: list[str] = []
    hook = next((s for s in sections if s["role"] == "hook"), None)
    cta = next((s for s in sections if s["role"] == "cta"), None)
    magnet = (cta or {}).get("lead_magnet") if cta else None
    if hook and magnet:
        hook_words = {w for w in _words(hook["onscreen"] + " " + hook["narration"])
                      if w not in _STOPWORDS and len(w) > 3}
        offer_words = {w for w in _words(magnet["offer"])
                       if w not in _STOPWORDS and len(w) > 3}
        if hook_words and offer_words and not (hook_words & offer_words):
            warnings.append(
                "lead magnet offer shares no words with the hook promise; "
                "align the CTA offer with what the hook promised")
    return warnings


def section_starts(durations: list[float], gaps: list[float]) -> list[float]:
    """Start time of each section given durations and the gaps between them."""
    starts: list[float] = []
    cursor = 0.0
    for index, duration in enumerate(durations):
        starts.append(round(cursor, 3))
        cursor += float(duration)
        if index < len(gaps):
            cursor += float(gaps[index])
    return starts


def estimated_captions(text: str, start: float, duration: float) -> list[list[Any]]:
    """Proportional sentence captions — fallback only, always flagged.

    Used solely when transcription produced nothing for a section. Callers
    must surface that these timings are estimated, not heard.
    """
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", (text or "").strip()) if s.strip()]
    if not sentences or duration <= 0:
        return []
    weights = [max(1, len(_words(s))) for s in sentences]
    total = float(sum(weights))
    captions: list[list[Any]] = []
    cursor = float(start)
    for sentence, weight in zip(sentences, weights):
        span = duration * weight / total
        captions.append([round(cursor, 3), round(cursor + span, 3), sentence])
        cursor += span
    if captions:
        captions[-1][1] = round(float(start) + float(duration), 3)
    return captions


def assemble(
    sections: list[dict[str, Any]],
    section_results: list[dict[str, Any]],
) -> dict[str, Any]:
    """Combine per-section narration results into one timeline.

    ``section_results`` come from ``narrate_with_captions`` per section and
    carry ``duration`` plus heard ``captions`` (possibly empty). Returns the
    merged captions (heard timings offset per section; estimated flagged),
    the section boundaries for template cards, and the total duration
    including inter-section gaps (which match the audio assembly gaps).
    """
    if len(sections) != len(section_results):
        raise ValidationError("sections and section_results length mismatch")
    durations = [float(r.get("duration") or 0.0) for r in section_results]
    gaps = [role_profile(s["role"])["gap_after"] for s in sections[:-1]]
    starts = section_starts(durations, gaps)

    captions: list[list[Any]] = []
    boundaries: list[dict[str, Any]] = []
    warnings: list[str] = []
    for index, (section, result, start, duration) in enumerate(
            zip(sections, section_results, starts, durations)):
        heard = result.get("captions") or []
        if heard:
            for c_start, c_end, c_text in heard:
                captions.append([
                    round(start + float(c_start), 3),
                    round(start + float(c_end), 3),
                    str(c_text),
                ])
        else:
            captions.extend(estimated_captions(section["narration"], start, duration))
            warnings.append(
                f"section {index + 1} ({section['role']}) has estimated caption "
                "timings (transcription unavailable); timings are not heard timings")
            if result.get("transcription_error"):
                warnings.append(
                    f"section {index + 1} transcription: {result['transcription_error']}")
        boundaries.append({
            "index": index,
            "role": section["role"],
            "block": section.get("block"),
            "start": start,
            "end": round(start + duration, 3),
            "onscreen": section["onscreen"],
            "lead_magnet": section.get("lead_magnet"),
        })
    total = round((starts[-1] + durations[-1]) if starts else 0.0, 3)
    captions.sort(key=lambda c: c[0])
    return {
        "captions": captions,
        "boundaries": boundaries,
        "gaps": gaps,
        "starts": starts,
        "duration": total,
        "warnings": warnings,
    }
