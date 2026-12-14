"""Release readiness verification (Phase 16).

End-to-end release gate as data: version single-sourcing, SBOM validity,
the exactly-13 studios/agents invariant, doctor + database health, the CLI
command registry, the web route surface, and the CI workflow definition.
Each check is ``{check, ok, detail, required}`` (the doctor shape);
required failures flip ``ready_to_release``. A dirty git tree and missing
optional files are warnings, not blockers. Performance budgets (Phase 15)
can be included on request — they are informational, never required.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from . import VERSION
from .cli import COMMANDS as CLI_COMMANDS
from .errors import ValidationError

_CRITICAL_CLI = (
    "doctor", "providers", "provider-registry", "render-backends",
    "video-styles", "command-center", "perf",
    "release-check", "project", "plan", "run", "status", "workflows",
    "trace", "brief", "shared-timeline", "character-intelligence",
    "shorts-preflight", "music-plan", "learning-preview", "scene-plan",
    "pending", "quality", "speak", "transcribe", "web", "version",
)
_CRITICAL_ROUTES = (
    "/api/health", "/api/doctor", "/api/providers/registry",
    "/api/render-backends", "/api/video-styles",
    "/api/command-center", "/api/performance", "/api/release-check",
    "/api/projects", "/api/projects/<project_id>/shared-timeline",
    "/api/projects/<project_id>/character-intelligence",
    "/api/workflows", "/api/pending-approvals",
    "/dashboard.css", "/dashboard.js",
)


def _check(name: str, ok: bool, detail: str, required: bool = True) -> dict[str, Any]:
    return {"check": name, "ok": bool(ok), "detail": detail, "required": required}


class ReleaseCheck:
    """Release gate over a ZeroStudio and a repository root."""

    def __init__(self, studio: Any = None, root: Path | str | None = None) -> None:
        self.studio = studio
        self.root = Path(root) if root is not None else Path(__file__).resolve().parents[1]

    def check(self, *, include_performance: bool = False) -> dict[str, Any]:
        if not isinstance(include_performance, bool):
            raise ValidationError("include_performance must be a boolean")
        studio = self.studio
        checks: list[dict[str, Any]] = []

        pyproject_path = self.root / "pyproject.toml"
        pyproject = pyproject_path.read_text(encoding="utf-8") if pyproject_path.is_file() else ""
        checks.append(_check(
            "version_single_source",
            'attr = "zero.VERSION"' in pyproject,
            f"zero.VERSION={VERSION}; pyproject dynamic attr "
            + ("found" if 'attr = "zero.VERSION"' in pyproject else "MISSING"),
        ))

        sbom_path = self.root / "SBOM.json"
        sbom_ok, sbom_detail = False, "SBOM.json missing"
        if sbom_path.is_file():
            try:
                sbom = json.loads(sbom_path.read_text(encoding="utf-8"))
                component = (sbom.get("metadata") or {}).get("component") or {}
                components = sbom.get("components") or []
                sbom_ok = (
                    sbom.get("bomFormat") == "CycloneDX"
                    and component.get("version") == VERSION
                    and len(components) > 0
                )
                sbom_detail = (
                    f"CycloneDX, component v{component.get('version')}, "
                    f"{len(components)} component(s)"
                )
            except (ValueError, TypeError) as exc:
                sbom_detail = f"SBOM.json unreadable: {exc}"
        checks.append(_check("sbom", sbom_ok, sbom_detail))

        if studio is not None:
            studios = studio.studio_status()
            checks.append(_check(
                "studio_count", len(studios) == 13,
                f"{len(studios)} studios registered (expected 13)"))
            agents = list(studio.agents.values())
            checks.append(_check(
                "agent_count", len(agents) == 13,
                f"{len(agents)} agents registered (expected 13)"))
            doctor = studio.doctor()
            required_failed = [
                c["check"] for c in doctor.get("checks") or []
                if c.get("required") and not c.get("ok")
            ]
            checks.append(_check(
                "doctor", doctor.get("ready") and not required_failed,
                "ready" if doctor.get("ready") and not required_failed
                else f"required failures: {required_failed or 'doctor not ready'}"))
            database = studio.database_status()
            checks.append(_check(
                "database", bool(database.get("ok")),
                f"integrity {database.get('integrity')}, schema "
                f"v{database.get('schema_version')}/v{database.get('expected_schema_version')}"))

        missing_cli = [c for c in _CRITICAL_CLI if c not in CLI_COMMANDS]
        checks.append(_check(
            "cli_commands", not missing_cli,
            "all critical commands registered" if not missing_cli
            else f"missing: {missing_cli}"))

        routes_ok, routes_detail = False, "web app unavailable"
        if studio is not None:
            from .web import create_app

            app = create_app(studio, api_token="")
            paths = {rule.rule for rule in app.url_map.iter_rules()}
            missing_routes = [r for r in _CRITICAL_ROUTES if r not in paths]
            routes_ok = not missing_routes
            routes_detail = ("all critical routes registered" if routes_ok
                             else f"missing routes: {missing_routes}")
        checks.append(_check("web_routes", routes_ok, routes_detail))

        workflow_path = self.root / ".github" / "workflows" / "zero-ci.yml"
        workflow_text = workflow_path.read_text(encoding="utf-8") if workflow_path.is_file() else ""
        checks.append(_check(
            "ci_workflow",
            "pip install" in workflow_text and "unittest" in workflow_text,
            "zero-ci.yml installs the package and runs the suite"
            if workflow_text else "zero-ci.yml missing"))

        checks.append(_check(
            "license_notes", (self.root / "THIRD_PARTY_LICENSES.md").is_file(),
            "THIRD_PARTY_LICENSES.md present", required=False))

        dirty = self._git_dirty()
        checks.append(_check(
            "clean_tree", dirty is False,
            "working tree clean" if dirty is False
            else "uncommitted changes present" if dirty is True
            else "not a git repository (or git unavailable)", required=False))

        if include_performance and studio is not None:
            perf = studio.performance_report(repeats=1)
            checks.append(_check(
                "performance", bool(perf.get("within_budgets")),
                f"slowest operation: {perf.get('slowest')}", required=False))

        required_failed = [c for c in checks if c["required"] and not c["ok"]]
        warnings = [c for c in checks if not c["required"] and not c["ok"]]
        return {
            "version": VERSION,
            "ready_to_release": not required_failed,
            "checks": checks,
            "required_failures": [c["check"] for c in required_failed],
            "warnings": [c["check"] for c in warnings],
        }

    def _git_dirty(self) -> bool | None:
        try:
            proc = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=str(self.root), capture_output=True, text=True, timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if proc.returncode != 0:
            return None
        return bool(proc.stdout.strip())
