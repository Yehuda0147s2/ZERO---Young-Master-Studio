"""Shared data models for ZERO.

Plain dataclasses and string enums. No ORM: the SQLite layer stores these as
rows and hands them back through ``from_row``. Keeping them dependency-free
means agents, the web API and the CLI can all exchange the same objects.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class TaskStatus(StrEnum):
    PENDING = "Pending"
    RUNNING = "Running"
    WAITING_FOR_APPROVAL = "WaitingForApproval"
    COMPLETED = "Completed"
    FAILED = "Failed"
    CANCELLED = "Cancelled"
    SKIPPED = "Skipped"


class WorkflowStatus(StrEnum):
    DRAFT = "Draft"
    RUNNING = "Running"
    PAUSED = "Paused"
    WAITING_FOR_APPROVAL = "WaitingForApproval"
    COMPLETED = "Completed"
    FAILED = "Failed"
    CANCELLED = "Cancelled"


class AssetKind(StrEnum):
    VIDEO = "video"
    AUDIO = "audio"
    IMAGE = "image"
    MODEL = "model"
    SCRIPT = "script"
    DOCUMENT = "document"
    TIMELINE = "timeline"
    OTHER = "other"


TERMINAL_TASK_STATES = {
    TaskStatus.COMPLETED,
    TaskStatus.FAILED,
    TaskStatus.CANCELLED,
    TaskStatus.SKIPPED,
}

ACTIVE_WORKFLOW_STATES = {
    WorkflowStatus.RUNNING,
    WorkflowStatus.PAUSED,
    WorkflowStatus.WAITING_FOR_APPROVAL,
}


def _json_load(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


@dataclass
class TaskSpec:
    """A node in a workflow plan, declared before execution."""

    key: str
    agent: str
    name: str
    depends_on: tuple[str, ...] = ()
    requires_approval: bool = False
    max_attempts: int = 2
    params: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "agent": self.agent,
            "name": self.name,
            "depends_on": list(self.depends_on),
            "requires_approval": self.requires_approval,
            "max_attempts": self.max_attempts,
            "params": dict(self.params),
        }


@dataclass
class TaskRecord:
    id: str
    workflow_id: str
    key: str
    agent: str
    name: str
    status: TaskStatus
    progress: float = 0.0
    attempts: int = 0
    max_attempts: int = 2
    requires_approval: bool = False
    depends_on: tuple[str, ...] = ()
    params: dict[str, Any] = field(default_factory=dict)
    output: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    summary: str = ""
    warnings: list[str] = field(default_factory=list)
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    started_at: str = ""
    finished_at: str = ""

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "TaskRecord":
        return cls(
            id=row["id"],
            workflow_id=row["workflow_id"],
            key=row["key"],
            agent=row["agent"],
            name=row["name"],
            status=TaskStatus(row["status"]),
            progress=float(row.get("progress") or 0.0),
            attempts=int(row.get("attempts") or 0),
            max_attempts=int(row.get("max_attempts") or 2),
            requires_approval=bool(row.get("requires_approval")),
            depends_on=tuple(_json_load(row.get("depends_on"), [])),
            params=_json_load(row.get("params"), {}),
            output=_json_load(row.get("output"), {}),
            error=row.get("error") or "",
            summary=row.get("summary") or "",
            warnings=_json_load(row.get("warnings"), []),
            artifacts=_json_load(row.get("artifacts"), []),
            started_at=row.get("started_at") or "",
            finished_at=row.get("finished_at") or "",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "workflow_id": self.workflow_id,
            "key": self.key,
            "agent": self.agent,
            "name": self.name,
            "status": str(self.status),
            "progress": self.progress,
            "attempts": self.attempts,
            "max_attempts": self.max_attempts,
            "requires_approval": self.requires_approval,
            "depends_on": list(self.depends_on),
            "params": self.params,
            "output": self.output,
            "error": self.error,
            "summary": self.summary,
            "warnings": self.warnings,
            "artifacts": self.artifacts,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


@dataclass
class WorkflowRecord:
    id: str
    project_id: str
    name: str
    request: str
    status: WorkflowStatus
    created_at: str = ""
    updated_at: str = ""
    started_at: str = ""
    finished_at: str = ""
    error: str = ""

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "WorkflowRecord":
        return cls(
            id=row["id"],
            project_id=row["project_id"],
            name=row["name"],
            request=row.get("request") or "",
            status=WorkflowStatus(row["status"]),
            created_at=row.get("created_at") or "",
            updated_at=row.get("updated_at") or "",
            started_at=row.get("started_at") or "",
            finished_at=row.get("finished_at") or "",
            error=row.get("error") or "",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "name": self.name,
            "request": self.request,
            "status": str(self.status),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": self.error,
        }


@dataclass
class ProjectRecord:
    id: str
    name: str
    kind: str
    description: str
    root: str
    status: str
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "ProjectRecord":
        return cls(
            id=row["id"],
            name=row["name"],
            kind=row.get("kind") or "general",
            description=row.get("description") or "",
            root=row["root"],
            status=row.get("status") or "active",
            created_at=row.get("created_at") or "",
            updated_at=row.get("updated_at") or "",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "description": self.description,
            "root": self.root,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class AssetRecord:
    id: str
    project_id: str
    kind: AssetKind
    path: str
    sha256: str
    bytes: int = 0
    width: int = 0
    height: int = 0
    duration: float = 0.0
    license: str = ""
    creator: str = ""
    source: str = ""
    created_at: str = ""

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "AssetRecord":
        return cls(
            id=row["id"],
            project_id=row["project_id"],
            kind=AssetKind(row["kind"]),
            path=row["path"],
            sha256=row.get("sha256") or "",
            bytes=int(row.get("bytes") or 0),
            width=int(row.get("width") or 0),
            height=int(row.get("height") or 0),
            duration=float(row.get("duration") or 0.0),
            license=row.get("license") or "",
            creator=row.get("creator") or "",
            source=row.get("source") or "",
            created_at=row.get("created_at") or "",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "kind": str(self.kind),
            "path": self.path,
            "sha256": self.sha256,
            "bytes": self.bytes,
            "width": self.width,
            "height": self.height,
            "duration": self.duration,
            "license": self.license,
            "creator": self.creator,
            "source": self.source,
            "created_at": self.created_at,
        }
