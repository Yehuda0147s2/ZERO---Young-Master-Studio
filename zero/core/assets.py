"""Asset library with hashing, media probing and licence metadata.

Imports are always copies into the project folder, never moves, so the user's
original file is untouched. Duplicate content (same SHA-256 in the same
project) is rejected instead of silently added twice.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Iterable

from ..errors import NotFound, ValidationError
from .db import Database, new_id, utcnow
from .media import probe, sha256_file
from .models import AssetKind, AssetRecord

# Studio-owned namespaces under ``assets/``: MusicStudio writes beds to
# ``assets/music/`` and CharacterStudio writes pose sheets to
# ``assets/character/<tag>/``. These are generated artifacts tracked by their
# own manifests, not AssetLibrary imports, so orphan detection skips them
# (and reports them separately as generated files).
GENERATED_ASSET_DIRS = frozenset({"music", "character"})

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
AUDIO_EXT = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
MODEL_EXT = {".glb", ".gltf", ".obj", ".fbx"}
SCRIPT_EXT = {".txt", ".md", ".srt", ".ass", ".json", ".yaml", ".yml"}
DOC_EXT = {".pdf", ".docx", ".csv"}


def detect_kind(path: Path) -> AssetKind:
    suffix = path.suffix.lower()
    if suffix in VIDEO_EXT:
        return AssetKind.VIDEO
    if suffix in AUDIO_EXT:
        return AssetKind.AUDIO
    if suffix in IMAGE_EXT:
        return AssetKind.IMAGE
    if suffix in MODEL_EXT:
        return AssetKind.MODEL
    if suffix in SCRIPT_EXT:
        return AssetKind.SCRIPT
    if suffix in DOC_EXT:
        return AssetKind.DOCUMENT
    return AssetKind.OTHER


class AssetLibrary:
    """Import, list, verify and clean project assets."""

    def __init__(self, db: Database, projects: Any) -> None:
        self.db = db
        self.projects = projects

    # ------------------------------------------------------------------ import
    def import_file(
        self,
        project_id: str,
        source: Path | str,
        *,
        kind: AssetKind | str | None = None,
        license: str = "",
        creator: str = "",
        source_url: str = "",
        copy: bool = True,
    ) -> AssetRecord:
        self.projects.get(project_id)
        src = Path(source)
        if not src.is_file():
            raise NotFound(f"asset file not found: {src}")
        digest = sha256_file(src)
        existing = self.db.one(
            "SELECT * FROM assets WHERE project_id = ? AND sha256 = ?", (project_id, digest)
        )
        if existing:
            return AssetRecord.from_row(existing)

        resolved_kind = AssetKind(kind) if kind else detect_kind(src)
        if resolved_kind in (AssetKind.AUDIO, AssetKind.VIDEO) and not AUTH_KINDS.get(resolved_kind, True):
            raise ValidationError("unsupported media")

        target_dir = self.projects.path_for(project_id, "assets", str(resolved_kind))
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / src.name
        counter = 1
        while target.exists():
            target = target_dir / f"{src.stem}-{counter}{src.suffix}"
            counter += 1
        if copy:
            shutil.copy2(src, target)
        else:
            target = src

        info = probe(target) if resolved_kind in (AssetKind.VIDEO, AssetKind.AUDIO) else {}
        asset_id = new_id("ast")
        self.db.execute(
            "INSERT INTO assets(id, project_id, kind, path, sha256, bytes, width, height, duration, "
            "license, creator, source, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                asset_id, project_id, str(resolved_kind), str(target), digest,
                target.stat().st_size, int(info.get("width") or 0), int(info.get("height") or 0),
                float(info.get("duration") or 0.0), license, creator, source_url, utcnow(),
            ),
        )
        self.db.emit(
            "asset.imported",
            {"name": target.name, "kind": str(resolved_kind), "bytes": target.stat().st_size,
             "license": license},
            project_id=project_id,
        )
        return self.get(asset_id)

    # ------------------------------------------------------------------ read
    def get(self, asset_id: str) -> AssetRecord:
        row = self.db.one("SELECT * FROM assets WHERE id = ?", (asset_id,))
        if not row:
            raise NotFound(f"asset not found: {asset_id}")
        return AssetRecord.from_row(row)

    def list(self, project_id: str, *, kind: AssetKind | str | None = None) -> list[AssetRecord]:
        sql = "SELECT * FROM assets WHERE project_id = ?"
        params: list[Any] = [project_id]
        if kind:
            sql += " AND kind = ?"
            params.append(str(kind))
        sql += " ORDER BY created_at DESC"
        return [AssetRecord.from_row(r) for r in self.db.query(sql, params)]

    # ------------------------------------------------------------------ verify
    def verify(self, asset: AssetRecord) -> dict[str, Any]:
        path = Path(asset.path)
        result = {"id": asset.id, "path": str(path), "exists": path.is_file(), "hash_ok": False,
                  "probe": {}, "problems": []}
        if not result["exists"]:
            result["problems"].append("file missing")
            return result
        result["hash_ok"] = sha256_file(path) == asset.sha256
        if not result["hash_ok"]:
            result["problems"].append("content changed since import (hash mismatch)")
        if asset.kind in (AssetKind.VIDEO, AssetKind.AUDIO):
            info = probe(path)
            result["probe"] = info
            if not info["ok"]:
                result["problems"].append(info.get("error") or "unreadable media")
        return result

    def verify_project(self, project_id: str) -> dict[str, Any]:
        assets = self.list(project_id)
        reports = [self.verify(a) for a in assets]
        broken = [r for r in reports if r["problems"]]
        unused, generated = self._partition_asset_files(project_id)
        return {
            "project_id": project_id,
            "assets": len(assets),
            "broken": broken,
            "orphaned_files": [str(p) for p in unused],
            "generated_files": [str(p) for p in generated[:20]],
            "generated_count": len(generated),
            "ok": not broken,
        }

    def _partition_asset_files(self, project_id: str) -> tuple[list[Path], list[Path]]:
        """Split unregistered files under ``assets/`` into orphans vs generated.

        Registered imports live in ``assets/<kind>/``; studio outputs live in
        ``GENERATED_ASSET_DIRS``. Anything else unregistered is an orphan.
        """
        known = {Path(a.path).resolve() for a in self.list(project_id)}
        root = self.projects.path_for(project_id, "assets")
        orphans: list[Path] = []
        generated: list[Path] = []
        if root.exists():
            for file in sorted(root.rglob("*")):
                if not file.is_file() or file.resolve() in known:
                    continue
                rel = file.relative_to(root)
                if len(rel.parts) > 1 and rel.parts[0] in GENERATED_ASSET_DIRS:
                    generated.append(file)
                else:
                    orphans.append(file)
        return orphans, generated

    def orphans(self, project_id: str) -> list[Path]:
        """Unregistered files under ``assets/<kind>/`` (not studio-generated)."""
        return self._partition_asset_files(project_id)[0]

    def generated_files(self, project_id: str) -> list[Path]:
        """Studio-generated files under ``assets/music|character/``."""
        return self._partition_asset_files(project_id)[1]

    # ------------------------------------------------------------------ update
    def update_metadata(
        self,
        asset_id: str,
        *,
        license: str | None = None,
        creator: str | None = None,
        source_url: str | None = None,
    ) -> AssetRecord:
        asset = self.get(asset_id)
        self.db.execute(
            "UPDATE assets SET license = ?, creator = ?, source = ? WHERE id = ?",
            (
                asset.license if license is None else license,
                asset.creator if creator is None else creator,
                asset.source if source_url is None else source_url,
                asset_id,
            ),
        )
        return self.get(asset_id)

    def delete(self, asset_id: str, *, confirm: bool = False) -> None:
        if not confirm:
            raise ValidationError("deleting an asset requires confirm=True")
        asset = self.get(asset_id)
        path = Path(asset.path)
        if path.is_file():
            path.unlink()
        self.db.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
        self.db.emit("asset.deleted", {"name": path.name}, project_id=asset.project_id)

    def usage(self, project_id: str) -> dict[str, int]:
        counts: dict[str, int] = {}
        for asset in self.list(project_id):
            counts[str(asset.kind)] = counts.get(str(asset.kind), 0) + 1
        return counts


# Audio and video are always accepted; kept as a hook for future restrictions.
AUTH_KINDS: dict[AssetKind, bool] = {
    AssetKind.VIDEO: True,
    AssetKind.AUDIO: True,
}


def summarise(assets: Iterable[AssetRecord]) -> list[dict[str, Any]]:
    return [a.to_dict() for a in assets]
