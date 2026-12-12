"""Command Center integration (Phase 14).

One read-only snapshot that joins the surfaces an operator actually needs
together: doctor readiness, database health, projects, recent workflows
(with normalized status counts), the approvals inbox, the Phase 13 provider
registry summary/gaps, studio availability, and recent events. Derived
``attention`` items call out what needs a human (pending approvals, failed
required checks, unhealthy database, failed recent workflows, provider
gaps). Nothing is executed, approved, or mutated from here — approving
still goes through the existing task endpoints.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from .errors import ValidationError


def _norm_status(value: Any) -> str:
    text = str(value or "")
    return text.rsplit(".", 1)[-1].lower() or "unknown"


class CommandCenter:
    """Aggregated operator snapshot over a ZeroStudio."""

    def __init__(self, studio: Any) -> None:
        self.studio = studio

    def snapshot(
        self,
        *,
        limit: int = 20,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValidationError("limit must be an integer")
        if not (1 <= limit <= 100):
            raise ValidationError("limit must be between 1 and 100")
        studio = self.studio

        project = None
        if project_id:
            project = studio.projects.get(project_id).to_dict()  # NotFound propagates
            projects = [project]
        else:
            projects = studio.list_projects(include_archived=True)
        project_summaries = [
            {
                "id": p.get("id"),
                "name": p.get("name"),
                "kind": p.get("kind"),
                "status": _norm_status(p.get("status")),
                "created_at": p.get("created_at"),
            }
            for p in projects[:limit]
        ]

        workflows = studio.workflows(project_id, limit=limit)
        workflow_summaries = [
            {
                "id": w.get("id"),
                "name": w.get("name"),
                "project_id": w.get("project_id"),
                "status": _norm_status(w.get("status")),
                "error": w.get("error") or "",
                "updated_at": w.get("updated_at"),
            }
            for w in workflows
        ]
        workflow_status_counts = dict(Counter(w["status"] for w in workflow_summaries))

        pending = studio.pending_approvals()
        if project_id:
            pending = [p for p in pending if p.get("project_id") == project_id]

        doctor = studio.doctor()
        checks = list(doctor.get("checks") or [])
        required_failed = [
            c["check"] for c in checks if c.get("required") and not c.get("ok")
        ]
        database = doctor.get("database") or {}

        registry = studio.provider_registry()
        studios = studio.studio_status()
        studio_summaries = [
            {
                "id": s.get("id"),
                "title": s.get("title"),
                "available": s.get("available", True),
                "status": s.get("status") or "",
            }
            for s in studios
        ]

        events = studio.db.recent_events(limit)
        event_summaries = [
            {
                "id": e.get("id"),
                "kind": e.get("kind"),
                "workflow_id": e.get("workflow_id"),
                "task_id": e.get("task_id"),
                "project_id": e.get("project_id"),
                "ts": e.get("ts"),
            }
            for e in events
        ]

        attention: list[str] = []
        if pending:
            attention.append(
                f"{len(pending)} task(s) waiting for approval — review the approvals inbox")
        for name in required_failed:
            attention.append(f"required doctor check failed: {name}")
        if database and not database.get("ok"):
            attention.append("database integrity check failed — run db-verify")
        failed_recent = [w for w in workflow_summaries if w["status"] == "failed"]
        if failed_recent:
            attention.append(
                f"{len(failed_recent)} recent workflow(s) failed — inspect workflow detail")
        gaps = registry.get("gaps") or []
        if gaps:
            attention.append(
                f"{len(gaps)} provider capability gap(s): "
                + ", ".join(g["capability"] for g in gaps))

        return {
            "ready": bool(doctor.get("ready")) and bool(database.get("ok", True)),
            "product": doctor.get("product"),
            "version": doctor.get("version"),
            "credit": doctor.get("credit"),
            "project_id": project_id,
            "doctor": {
                "ready": doctor.get("ready"),
                "checks": len(checks),
                "required_failed": required_failed,
            },
            "database": {
                "ok": database.get("ok"),
                "integrity": database.get("integrity"),
                "schema_version": database.get("schema_version"),
                "expected_schema_version": database.get("expected_schema_version"),
            },
            "projects": {
                "total": len(projects),
                "items": project_summaries,
            },
            "workflows": {
                "recent": workflow_summaries,
                "status_counts": workflow_status_counts,
            },
            "pending_approvals": pending,
            "providers": {
                "summary": registry.get("summary"),
                "capabilities": registry.get("capabilities"),
                "gaps": gaps,
            },
            "studios": {
                "total": len(studio_summaries),
                "items": studio_summaries,
            },
            "recent_events": event_summaries,
            "attention": attention,
        }
