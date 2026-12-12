"""Shared production timeline (Phase 7).

One project-level view every studio can read: the edit timeline
(``timeline.json`` clips/tracks/markers, via Timeline Studio), the
production stages (from a Phase 6 brief — freshly built from a request or
reused from the saved ``production.json``), and live workflow step states
when a workflow is supplied. Built snapshots can be persisted as
``production_timeline.json`` so pre-production and edit decisions travel
with the project folder.

Read-only by design: building a shared timeline never edits the edit
timeline, runs a workflow, or mutates the brief. ``save()`` writes only
the snapshot document.
"""

from __future__ import annotations

from typing import Any

from .errors import NotFound, ValidationError


def _norm_status(raw: Any) -> str:
    text = str(raw or "")
    return text.rsplit(".", 1)[-1].lower() or "planned"


class SharedProductionTimeline:
    """Builds shared timeline snapshots on top of a ZeroStudio container."""

    def __init__(self, studio: Any) -> None:
        self.studio = studio

    def build(
        self,
        project_id: str,
        *,
        workflow_id: str | None = None,
        request: str | None = None,
        kind: str = "short",
        options: dict[str, Any] | None = None,
        use_model: bool = False,
    ) -> dict[str, Any]:
        studio = self.studio
        project = studio.projects.get(project_id)  # NotFound propagates
        timeline_studio = studio.studios.get("timeline")
        edit = timeline_studio.read(project_id)
        validation = timeline_studio.validate(project_id)

        brief: dict[str, Any] | None = None
        source = "none"
        if request:
            from .director import ProductionDirector

            brief = ProductionDirector(studio).brief(
                project_id, request, kind=kind,
                options=options, use_model=use_model)
            source = "request"
        else:
            try:
                brief = studio.projects.read_json(project_id, "production.json")
                source = "saved_brief"
            except NotFound:
                brief = None

        trace_steps: dict[str, dict[str, Any]] = {}
        if workflow_id:
            trace = studio.orchestration_trace(workflow_id)  # NotFound propagates
            if trace.get("project_id") != project_id:
                raise ValidationError(
                    "workflow belongs to a different project")
            trace_steps = {s["key"]: s for s in trace.get("steps") or []}

        phases = (brief or {}).get("phases") or []
        consumers: dict[str, list[str]] = {}
        for phase in phases:
            for dep in phase.get("depends_on") or []:
                consumers.setdefault(dep, []).append(phase.get("key"))
        stages: list[dict[str, Any]] = []
        for index, phase in enumerate(phases):
            step = trace_steps.get(phase.get("key"), {})
            stages.append({
                "order": index,
                "key": phase.get("key"),
                "name": phase.get("name"),
                "agent": phase.get("agent"),
                "studio": phase.get("studio"),
                "depends_on": list(phase.get("depends_on") or []),
                "consumers": sorted(consumers.get(phase.get("key"), [])),
                "requires_approval": bool(phase.get("requires_approval")),
                "expected_outputs": list(phase.get("expected_outputs") or []),
                "status": _norm_status(step.get("status")) if step else "planned",
                "attempts": step.get("attempts", 0),
                "started_at": step.get("started_at"),
                "finished_at": step.get("finished_at"),
            })

        tracks = [
            {
                "id": track.get("id"),
                "kind": track.get("kind"),
                "clips": len(track.get("clips") or []),
                "duration": round(sum(
                    float(c.get("duration") or 0.0)
                    for c in track.get("clips") or []), 3),
            }
            for track in edit.get("tracks") or []
        ]
        clip_count = sum(t["clips"] for t in tracks)
        studios_involved = sorted({s["studio"] for s in stages if s["studio"]})
        completed = sum(1 for s in stages if s["status"] == "completed")
        return {
            "project_id": project_id,
            "project_name": project.name,
            "workflow_id": workflow_id,
            "source": source,
            "edit": {
                "fps": edit.get("fps"),
                "width": edit.get("width"),
                "height": edit.get("height"),
                "duration": edit.get("computed_duration", edit.get("duration", 0.0)),
                "tracks": tracks,
                "markers": list(edit.get("markers") or []),
            },
            "validation": validation,
            "brief": ({
                "plan_name": brief.get("plan_name"),
                "kind": (brief.get("goal") or {}).get("kind"),
                "can_produce": brief.get("can_produce"),
                "blockers": list(brief.get("blockers") or []),
            } if brief else None),
            "stages": stages,
            "summary": {
                "duration": edit.get("computed_duration", 0.0),
                "clip_count": clip_count,
                "track_count": len(tracks),
                "marker_count": len(edit.get("markers") or []),
                "stage_count": len(stages),
                "completed_stages": completed,
                "approvals": [s["key"] for s in stages if s["requires_approval"]],
                "studios": studios_involved,
            },
        }

    def save(self, project_id: str, timeline: dict[str, Any]) -> str:
        """Persist a snapshot as ``production_timeline.json`` (allowlisted)."""
        path = self.studio.projects.write_json(
            project_id, "production_timeline.json", timeline)
        return str(path)
