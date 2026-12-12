"""Provider Registry (Phase 13).

Read-only catalogue/routing view over ``ZeroModelManager``: every
registered provider with its capabilities and live availability, the
provider ``select()`` would route each capability to right now, and the
capability gaps (what ZERO will honestly do without a provider —
template planning, no TTS, etc.). Registering providers still happens
in the manager (``register()``); this module never downloads models,
probes beyond the providers' own ``status()``, or mutates configuration.
"""

from __future__ import annotations

from typing import Any

from ..errors import NotFound, ProviderUnavailable, ValidationError
from .base import Capability

CAPABILITIES = (
    Capability.TEXT,
    Capability.STRUCTURED,
    Capability.IMAGE,
    Capability.VIDEO,
    Capability.TTS,
    Capability.STT,
)

_GAP_NOTES = {
    Capability.TEXT: "no language model: deterministic template planning only (no invented text)",
    Capability.STRUCTURED: "no language model: deterministic template planning only (no invented text)",
    Capability.IMAGE: "no image provider: image generation unavailable",
    Capability.VIDEO: "no video provider: video generation unavailable",
    Capability.TTS: "no TTS provider: narration cannot be synthesised",
    Capability.STT: "no STT provider: transcription unavailable; captions can be authored directly",
}


class ProviderRegistry:
    """Catalogue and routing read model over a ZeroModelManager."""

    def __init__(self, manager: Any) -> None:
        self.manager = manager

    def catalog(self) -> dict[str, Any]:
        providers = [p.describe() for p in self.manager.providers]
        capabilities: dict[str, Any] = {}
        gaps = []
        for capability in CAPABILITIES:
            view = self.routing(capability)
            capabilities[capability] = {
                "available": view["available"],
                "selected": view["selected"],
                "offering": [p["id"] for p in view["providers"]],
            }
            if view["gap"]:
                gaps.append({"capability": capability, "note": _GAP_NOTES[capability]})
        available_ids = [p["id"] for p in providers if p["available"]]
        return {
            "providers": providers,
            "capabilities": capabilities,
            "defaults": self.manager.health()["defaults"],
            "gaps": gaps,
            "summary": {
                "total": len(providers),
                "available": len(available_ids),
                "available_ids": available_ids,
                "offline_only": set(available_ids) <= {"offline"},
            },
        }

    def routing(self, capability: str) -> dict[str, Any]:
        if capability not in CAPABILITIES:
            raise ValidationError(
                f"unknown capability {capability!r}; choose from {list(CAPABILITIES)}")
        available = [p.id for p in self.manager.available(capability)]
        selected = None
        detail = ""
        try:
            provider = self.manager.select(capability)
            selected = provider.id
            detail = provider.status().detail
        except ProviderUnavailable as exc:
            detail = str(exc)
        # A capability served only by the offline provider is a gap for
        # text-like work: offline refuses to fabricate text by design.
        gap = (not available) or (set(available) == {"offline"})
        return {
            "capability": capability,
            "available": available,
            "selected": selected,
            "detail": detail,
            "gap": gap,
            "providers": [
                p.describe() for p in self.manager.providers
                if capability in p.capabilities
            ],
        }

    def gaps(self) -> list[dict[str, Any]]:
        return self.catalog()["gaps"]

    def describe(self, provider_id: str) -> dict[str, Any]:
        provider = self.manager.get(provider_id)
        if provider is None:
            raise NotFound(f"provider not found: {provider_id}")
        return provider.describe()
