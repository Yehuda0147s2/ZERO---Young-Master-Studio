"""Project management: folders, metadata, backups and version history.

A project is a directory with three JSON documents (``project.json``,
``timeline.json``, ``assets.json``) plus subfolders for imported media and
renders. The database row is the index; the files are the portable source of
truth, so a project folder can be copied to another machine and re-imported.
"""

from __future__ import annotations

import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

from ..errors import NotFound, ValidationError
from .db import Database, new_id, utcnow, verify_database_file
from .models import ProjectRecord

EMPTY_TIMELINE: dict[str, Any] = {
    "version": 1,
    "fps": 24,
    "width": 1080,
    "height": 1920,
    "duration": 0.0,
    "tracks": [],
    "markers": [],
}

# Documents the platform is allowed to write into a project folder. Anything
# else is rejected so a bad agent cannot scribble over project metadata.
PROJECT_DOCUMENTS = {
    "project.json",
    "timeline.json",
    "assets.json",
    "story.json",
    "script.json",
    "lesson.json",
    "character.json",
    "architecture.json",
    "quality.json",
    "music.json",
    "production.json",
    "production_timeline.json",
}


def slugify(value: str, fallback: str = "project") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return slug[:48] or fallback


class ProjectManager:
    """Create, open and back up ZERO projects."""

    def __init__(self, db: Database, config: Any) -> None:
        self.db = db
        self.config = config

    # ------------------------------------------------------------------ create
    def create(
        self,
        name: str,
        *,
        kind: str = "general",
        description: str = "",
        width: int = 0,
        height: int = 0,
        fps: int = 0,
    ) -> ProjectRecord:
        if not name or not name.strip():
            raise ValidationError("project name is required")
        slug = slugify(name)
        project_id = new_id("prj")
        root = Path(self.config.projects_dir) / f"{slug}-{project_id.split('_')[-1]}"
        root.mkdir(parents=True, exist_ok=False)
        for sub in ("assets", "renders", "work", "scripts", "docs"):
            (root / sub).mkdir(exist_ok=True)

        stamp = utcnow()
        timeline = dict(EMPTY_TIMELINE)
        timeline["width"] = int(width or self.config.get("render_width", 1080))
        timeline["height"] = int(height or self.config.get("render_height", 1920))
        timeline["fps"] = int(fps or self.config.get("render_fps", 24))

        (root / "project.json").write_text(
            json.dumps(
                {
                    "id": project_id,
                    "name": name.strip(),
                    "kind": kind,
                    "description": description,
                    "created_at": stamp,
                    "brand": "ZERO — Young Master 3D Studio",
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (root / "timeline.json").write_text(json.dumps(timeline, indent=2) + "\n", encoding="utf-8")
        (root / "assets.json").write_text("[]\n", encoding="utf-8")

        self.db.execute(
            "INSERT INTO projects(id, name, kind, description, root, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 'active', ?, ?)",
            (project_id, name.strip(), kind, description, str(root), stamp, stamp),
        )
        self.db.emit("project.created", {"name": name, "kind": kind}, project_id=project_id)
        return self.get(project_id)

    # ------------------------------------------------------------------ read
    def get(self, project_id: str) -> ProjectRecord:
        row = self.db.one("SELECT * FROM projects WHERE id = ?", (project_id,))
        if not row:
            raise NotFound(f"project not found: {project_id}")
        return ProjectRecord.from_row(row)

    def list(self, *, include_archived: bool = False) -> list[ProjectRecord]:
        sql = "SELECT * FROM projects"
        if not include_archived:
            sql += " WHERE status = 'active'"
        sql += " ORDER BY updated_at DESC"
        return [ProjectRecord.from_row(r) for r in self.db.query(sql)]

    def touch(self, project_id: str) -> None:
        self.db.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (utcnow(), project_id))

    def archive(self, project_id: str) -> ProjectRecord:
        self.get(project_id)
        self.db.execute("UPDATE projects SET status = 'archived', updated_at = ? WHERE id = ?",
                        (utcnow(), project_id))
        self.db.emit("project.archived", {}, project_id=project_id)
        return self.get(project_id)

    # ------------------------------------------------------------------ files
    def path_for(self, project_id: str, *parts: str) -> Path:
        return Path(self.get(project_id).root).joinpath(*parts)

    def read_json(self, project_id: str, filename: str) -> Any:
        path = self.path_for(project_id, filename)
        if not path.is_file():
            raise NotFound(f"{filename} not found in project {project_id}")
        return json.loads(path.read_text(encoding="utf-8"))

    def write_json(self, project_id: str, filename: str, data: Any) -> Path:
        if filename not in PROJECT_DOCUMENTS:
            raise ValidationError(f"refusing to write unexpected project file: {filename}")
        path = self.path_for(project_id, filename)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)
        self.touch(project_id)
        return path

    # ------------------------------------------------------------------ backup
    def backup(self, project_id: str, note: str = "") -> Path:
        project = self.get(project_id)
        stamp = utcnow().replace(":", "").replace("-", "")
        target = Path(self.config.backups_dir) / f"{Path(project.root).name}-{stamp}.zip"
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for file in Path(project.root).rglob("*"):
                if file.is_file() and file.stat().st_size < 512 * 1024 * 1024:
                    archive.write(file, file.relative_to(project.root))
            if note:
                archive.writestr("BACKUP_NOTE.txt", note + "\n")
        self.db.emit("project.backup", {"archive": str(target), "note": note}, project_id=project_id)
        return target

    def backup_database(self) -> Path:
        """Snapshot via the SQLite backup API, then verify the result.

        A backup that does not pass verification is deleted and reported as
        an error — a corrupt backup must never look like a successful one.
        """
        stamp = utcnow().replace(":", "").replace("-", "")
        target = self.db.backup_to(Path(self.config.backups_dir) / f"zero-{stamp}.db")
        report = verify_database_file(target)
        if not report["ok"]:
            detail = report.get("error") or report.get("integrity") or "unknown"
            target.unlink(missing_ok=True)
            raise ValidationError(f"database backup failed verification: {detail}")
        return target

    def restore_database(self, source: Path | str) -> dict[str, Any]:
        """Restore the live database from a verified backup file.

        The current database is snapshotted first (``safety_backup`` in the
        result) so the operation is reversible. Unverified sources are
        refused by :meth:`Database.restore_from` before anything is touched.
        """
        safety = self.db.restore_from(Path(source))
        return {
            "restored_from": str(source),
            "safety_backup": str(safety),
            "report": self.db.integrity_report(),
        }

    def versions(self, project_id: str) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT * FROM events WHERE project_id = ? AND kind IN ('project.backup', 'project.version') "
            "ORDER BY id DESC LIMIT 50",
            (project_id,),
        )
        return rows

    def restore(self, project_id: str, archive: Path) -> ProjectRecord:
        """Restore a backup zip over the project folder after taking a backup."""
        project = self.get(project_id)
        archive = Path(archive)
        if not archive.is_file():
            raise NotFound(f"backup not found: {archive}")
        self.backup(project_id, note=f"pre-restore snapshot before {archive.name}")
        root = Path(project.root)
        with zipfile.ZipFile(archive) as bundle:
            for member in bundle.namelist():
                if member.startswith("BACKUP_NOTE.txt"):
                    continue
                bundle.extract(member, root)
        self.db.emit("project.restored", {"archive": str(archive)}, project_id=project_id)
        return self.get(project_id)

    # ------------------------------------------------------------------ storage
    def storage(self, project_id: str | None = None) -> dict[str, Any]:
        roots = [Path(self.get(project_id).root)] if project_id else [Path(p.root) for p in self.list(True)]
        total = 0
        files = 0
        for root in roots:
            if not root.exists():
                continue
            for file in root.rglob("*"):
                if file.is_file():
                    total += file.stat().st_size
                    files += 1
        return {"bytes": total, "files": files, "roots": [str(r) for r in roots]}

    def delete(self, project_id: str, *, confirm: bool = False) -> None:
        """Delete a project's files and row. Requires ``confirm=True``."""
        if not confirm:
            raise ValidationError("deleting a project requires confirm=True")
        project = self.get(project_id)
        self.backup(project_id, note="automatic backup before delete")
        shutil.rmtree(project.root, ignore_errors=True)
        self.db.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        self.db.emit("project.deleted", {"name": project.name}, project_id=project_id)
