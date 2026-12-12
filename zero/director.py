"""Production Director (Phase 6): pre-production briefs over the planner.

The director executes nothing. Given a project and a goal (request + kind +
options) it produces a *production brief*:

- **phases** — the plan's tasks in order, each annotated with its studio,
  direct dependencies, human-approval requirement, and the output keys its
  Phase 5 contract declares (``expected_outputs``);
- **approvals** — phase keys that will pause for a human decision;
- **readiness** — checks against the real machine and project: FFmpeg,
  model/TTS provider availability, project video assets, disk headroom
  (``required`` failures block production; the rest are warnings);
- **script** — structure summary (roles + estimated durations + warnings)
  when a structured Hook→Lock-in→Body→Rehook→Closing→CTA script is given;
- **contract_problems** — inter-agent wiring violations, if any;
- **can_produce / blockers** — the overall verdict.

Briefs can be saved into the project as ``production.json`` (allowlisted
via ``PROJECT_DOCUMENTS``) so pre-production decisions persist with the
project. The director sits above the orchestrator: it calls the same
``plan()`` the engine will run, so a brief can never describe a different
plan than the one ``submit()`` would execute.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .agents.contracts import contract_for, validate_specs
from .core.media import find_binary
from .errors import ValidationError
from .providers.base import Capability

PLAN_KINDS = ("short", "education", "music", "architecture", "character", "custom")

# Agent -> studio it adapts (mirrors the ctx.studio("...") calls).
AGENT_STUDIOS = {
    "asset": "assets",
    "timeline": "timeline",
    "script": "story",
    "character": "character",
    "video": "video",
    "music": "music",
    "animation": "animation",
    "subtitle": "subtitle",
    "thumbnail": "thumbnail",
    "education": "education",
    "architecture": "architecture",
    "quality": "quality",
    "publish": "publish",
}

LOW_DISK_BYTES = 1 << 30  # warn below ~1 GiB free on the data drive


def _check(name: str, ok: bool, detail: str, severity: str = "warning") -> dict[str, Any]:
    return {"check": name, "ok": bool(ok), "detail": detail, "severity": severity}


class ProductionDirector:
    """Builds production briefs on top of a :class:`ZeroStudio` container."""

    def __init__(self, studio: Any) -> None:
        self.studio = studio

    # ------------------------------------------------------------------ brief
    def brief(
        self,
        project_id: str,
        request: str,
        *,
        kind: str = "short",
        options: dict[str, Any] | None = None,
        use_model: bool = False,
    ) -> dict[str, Any]:
        studio = self.studio
        project = studio.projects.get(project_id)  # NotFound propagates
        if kind not in PLAN_KINDS:
            raise ValidationError(
                f"unknown plan kind {kind!r}; choose from {PLAN_KINDS}")
        if not str(request or "").strip():
            raise ValidationError("request must not be empty")
        options = dict(options or {})

        name, specs, meta = studio.orchestrator.plan(
            request, kind=kind, options=options, use_model=use_model)
        problems = validate_specs(specs)
        checks = self._readiness(project_id, specs, options)
        required_failed = [c for c in checks
                           if not c["ok"] and c["severity"] == "required"]

        phases: list[dict[str, Any]] = []
        for spec in specs:
            contract = contract_for(spec.agent)
            phases.append({
                "key": spec.key,
                "name": spec.name,
                "agent": spec.agent,
                "studio": AGENT_STUDIOS.get(spec.agent),
                "depends_on": list(spec.depends_on),
                "requires_approval": bool(spec.requires_approval),
                "expected_outputs": sorted(contract.provides) if contract else [],
            })
        approvals = [p["key"] for p in phases if p["requires_approval"]]

        blockers = problems + [c["detail"] for c in required_failed]
        return {
            "goal": {
                "project_id": project_id,
                "project_name": project.name,
                "request": request,
                "kind": kind,
                "use_model": bool(use_model),
            },
            "plan_name": name,
            "planner": meta.get("planner", "deterministic"),
            "phases": phases,
            "approvals": approvals,
            "readiness": checks,
            "contract_problems": problems,
            "script": (self._summarize_script(options["script"])
                       if options.get("script") else None),
            "can_produce": not blockers,
            "blockers": blockers,
        }

    # ------------------------------------------------------------------ checks
    def _readiness(
        self,
        project_id: str,
        specs: list[Any],
        options: dict[str, Any],
    ) -> list[dict[str, Any]]:
        studio = self.studio
        checks: list[dict[str, Any]] = []
        agents = {s.agent for s in specs}

        needs_render = bool(agents & {"video", "animation", "architecture", "quality"})
        ffmpeg = find_binary("ffmpeg")
        checks.append(_check(
            "ffmpeg", bool(ffmpeg),
            ffmpeg or "not found on PATH",
            severity="required" if needs_render else "warning"))

        models = [p.id for p in studio.providers.available(Capability.STRUCTURED)
                  if p.id != "offline"]
        checks.append(_check(
            "model_planner", True,
            (f"language model available: {', '.join(models)}" if models
             else "no language model installed; deterministic templates will "
                  "plan (explicit placeholders, no invented facts)")))

        if options.get("narration_text") or options.get("narration_audio") \
                or options.get("script"):
            voices = [p.id for p in studio.providers.available(Capability.TTS)]
            checks.append(_check(
                "tts_voice", bool(voices),
                (f"TTS available: {', '.join(voices)}" if voices
                 else "no TTS provider available; narration cannot be synthesised"),
                severity="required"))

        if agents & {"timeline", "video"}:
            videos = studio.assets.list(project_id, kind="video")
            checks.append(_check(
                "video_assets", bool(videos),
                (f"{len(videos)} video asset(s) in project" if videos
                 else "no video assets imported yet; import footage before the "
                      "timeline/video phases can run")))

        usage = shutil.disk_usage(studio.config.data_dir)
        checks.append(_check(
            "disk_space", usage.free >= LOW_DISK_BYTES,
            f"{usage.free / 1e9:.1f} GB free on the data drive"))

        return checks

    # ------------------------------------------------------------------ script
    @staticmethod
    def _summarize_script(raw: Any) -> dict[str, Any]:
        from . import scripting

        try:
            normalized = scripting.normalize_script(raw)
        except Exception as exc:  # ValidationError on structural problems
            return {"valid": False, "error": str(exc), "sections": [],
                    "warnings": [], "total_est_seconds": 0.0}
        sections = [
            {
                "role": sec.get("role"),
                "est_seconds": round(float(sec.get("estimated_duration") or 0.0), 1),
            }
            for sec in normalized.get("sections") or []
        ]
        return {
            "valid": True,
            "template": normalized.get("template"),
            "sections": sections,
            "warnings": [str(w) for w in normalized.get("warnings") or []],
            "total_est_seconds": round(
                sum(s["est_seconds"] for s in sections), 1),
        }

    # ------------------------------------------------------------------ save
    def save_brief(self, project_id: str, brief: dict[str, Any]) -> str:
        """Persist a brief as the project's ``production.json`` document."""
        self.studio.projects.write_json(project_id, "production.json", brief)
        project = self.studio.projects.get(project_id)
        return str(Path(project.root) / "production.json")
