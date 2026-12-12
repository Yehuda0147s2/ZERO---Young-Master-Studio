"""Studio contract and registry.

A studio is a self-describing capability provider. It holds the real
implementation; agents are the workflow-facing adapters. ``status()`` must tell
the truth about whether the studio can run here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Studio:
    id: str
    title: str
    description: str
    capabilities: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    notes: str = ""

    def status(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "available": True,
            "detail": "ready",
            "capabilities": list(self.capabilities),
            "tools": list(self.tools),
        }

    def describe(self) -> dict[str, Any]:
        return {
            **self.status(),
            "description": self.description,
            "notes": self.notes,
        }


class StudioRegistry:
    """Lookup and listing for the thirteen studios."""

    def __init__(self, studios: list[Studio]) -> None:
        self._studios = {studio.id: studio for studio in studios}

    def get(self, studio_id: str) -> Studio:
        from ..errors import NotFound

        studio = self._studios.get(studio_id)
        if studio is None:
            raise NotFound(f"studio not found: {studio_id}")
        return studio

    def has(self, studio_id: str) -> bool:
        return studio_id in self._studios

    def all(self) -> list[Studio]:
        return list(self._studios.values())

    def describe_all(self) -> list[dict[str, Any]]:
        return [studio.describe() for studio in self._studios.values()]

    def __len__(self) -> int:
        return len(self._studios)
