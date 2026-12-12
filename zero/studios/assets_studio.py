"""Asset Studio — import, hash, probe and licence-track project media."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import Studio


class AssetStudio(Studio):
    def __init__(self, assets: Any, projects: Any) -> None:
        super().__init__(
            id="assets",
            title="Asset Studio",
            description="Import media into a project with hashing, probing and licence metadata.",
            capabilities=("import", "verify", "list", "orphans"),
            tools=("sha256", "ffprobe", "sqlite"),
            notes="Imports are copies; originals are never moved or altered.",
        )
        self.assets = assets
        self.projects = projects

    def import_media(self, project_id: str, source: str, **metadata: Any) -> dict[str, Any]:
        record = self.assets.import_file(project_id, Path(source), **metadata)
        return record.to_dict()

    def list_media(self, project_id: str, kind: str | None = None) -> list[dict[str, Any]]:
        return [a.to_dict() for a in self.assets.list(project_id, kind=kind)]

    def verify(self, project_id: str) -> dict[str, Any]:
        return self.assets.verify_project(project_id)

    def usage(self, project_id: str) -> dict[str, Any]:
        return {
            "counts": self.assets.usage(project_id),
            "storage": self.projects.storage(project_id),
        }
