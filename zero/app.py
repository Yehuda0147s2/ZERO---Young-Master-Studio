"""Service container for the ZERO platform.

One object wires configuration, SQLite, projects, assets, providers, studios,
agents, the workflow engine and the orchestrator. The CLI and the web server
both use this instead of duplicating setup.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Any

from . import BRAND_LINE, PRODUCT_NAME, VERSION
from .agents import build_agent_registry
from .core import Database, ProjectManager, ZeroConfig
from .core.assets import AssetLibrary
from .core.media import find_binary, probe
from .core.models import TaskStatus
from .errors import NotFound, ValidationError
from .orchestrator import KINDS, ZeroOrchestrator
from .providers import ZeroModelManager
from .studios import build_registry

ROOT = Path(__file__).resolve().parents[1]

# Structured script for the tutorial video produced by ``studio.py tutorial``:
# hook → lock-in → body → rehook → body → closing → CTA with lead magnet.
TUTORIAL_SCRIPT: dict[str, Any] = {
    "template": "hook_lockin_v1",
    "sections": [
        {"role": "hook",
         "narration": "Welcome to Zero, Young Master 3D Studio.",
         "onscreen": "Welcome to ZERO"},
        {"role": "lockin",
         "narration": "In one short video: create a project, import your own "
                      "footage, and describe the video you want.",
         "onscreen": "Create · Import · Describe"},
        {"role": "body",
         "narration": "Zero plans it with thirteen studios, renders your "
                      "vertical short, places the 3D character inside the "
                      "export, and checks the pixels.",
         "onscreen": "13 studios plan + render + verify"},
        {"role": "rehook",
         "narration": "Here is the part most tools skip.",
         "onscreen": "The part most tools skip…"},
        {"role": "body",
         "narration": "Nothing publishes without your approval, and publishing "
                      "stays draft only, always.",
         "onscreen": "You approve. Nothing auto-publishes."},
        {"role": "closing",
         "narration": "That is Zero, in one short video.",
         "onscreen": "That's ZERO"},
        {"role": "cta",
         "narration": "Try the tutorial command on your own machine today.",
         "onscreen": "Try it today",
         "lead_magnet": {"offer": "Run the studio.py tutorial command on your "
                                   "own machine",
                         "keyword": "TUTORIAL"}},
    ],
}

TUTORIAL_NARRATION = " ".join(s["narration"] for s in TUTORIAL_SCRIPT["sections"])


class ZeroStudio:
    """The running studio platform."""

    def __init__(self, config: ZeroConfig) -> None:
        self.config = config.ensure_dirs()
        self.db = Database(config.db_path)
        self.projects = ProjectManager(self.db, config)
        self.assets = AssetLibrary(self.db, self.projects)
        self.providers = ZeroModelManager(config)
        self.studios = build_registry(
            projects=self.projects,
            assets=self.assets,
            config=self.config,
            providers=self.providers,
        )
        self.agents = build_agent_registry()
        from .core.workflow import WorkflowEngine

        self.engine = WorkflowEngine(
            self.db,
            self.agents,
            self.config,
            self.studios,
            self.providers,
            self.projects,
            self.assets,
        )
        self.orchestrator = ZeroOrchestrator(self.providers)
        self.engine.recover()

    # ------------------------------------------------------------------ open
    @classmethod
    def open(cls, root: Path | str | None = None) -> "ZeroStudio":
        return cls(ZeroConfig.load(root or ROOT))

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> "ZeroStudio":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ projects
    def create_project(self, name: str, **kwargs: Any) -> dict[str, Any]:
        return self.projects.create(name, **kwargs).to_dict()

    def list_projects(self, include_archived: bool = False) -> list[dict[str, Any]]:
        return [p.to_dict() for p in self.projects.list(include_archived=include_archived)]

    def ensure_project(self, name: str = "ZERO Workspace") -> dict[str, Any]:
        existing = self.projects.list()
        if existing:
            return existing[0].to_dict()
        return self.create_project(
            name,
            kind="general",
            description="Default workspace created on first launch.",
        )

    # ------------------------------------------------------------------ plans
    def plan(
        self,
        request: str,
        *,
        kind: str = "short",
        options: dict[str, Any] | None = None,
        use_model: bool = False,
    ) -> dict[str, Any]:
        name, specs, meta = self.orchestrator.plan(
            request, kind=kind, options=options, use_model=use_model
        )
        return {
            "name": name,
            "kind": kind,
            "tasks": [spec.to_dict() for spec in specs],
            "meta": meta,
        }

    def submit(
        self,
        project_id: str,
        request: str,
        *,
        kind: str = "short",
        options: dict[str, Any] | None = None,
        use_model: bool = False,
        start: bool = True,
    ) -> str:
        name, specs, meta = self.orchestrator.plan(
            request, kind=kind, options=options, use_model=use_model
        )
        workflow_id = self.engine.create(project_id, name, request, specs, plan_meta=meta)
        if start:
            self.engine.start(workflow_id)
        return workflow_id

    def run(
        self,
        project_id: str,
        request: str,
        *,
        kind: str = "short",
        options: dict[str, Any] | None = None,
        use_model: bool = False,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        workflow_id = self.submit(
            project_id, request, kind=kind, options=options, use_model=use_model, start=True
        )
        return self.engine.run(workflow_id, timeout=timeout)

    # ------------------------------------------------------------------ status
    def workflow(self, workflow_id: str) -> dict[str, Any]:
        return self.engine.report(workflow_id)

    def orchestration_trace(self, workflow_id: str) -> dict[str, Any]:
        """Agent communication graph for a workflow (declared vs observed)."""
        return self.engine.trace(workflow_id)

    # ------------------------------------------------------- production director
    def production_brief(
        self,
        project_id: str,
        request: str,
        *,
        kind: str = "short",
        options: dict[str, Any] | None = None,
        use_model: bool = False,
    ) -> dict[str, Any]:
        """Pre-production brief for a goal (Phase 6 Production Director)."""
        from .director import ProductionDirector

        return ProductionDirector(self).brief(
            project_id, request, kind=kind, options=options, use_model=use_model)

    def save_production_brief(
        self,
        project_id: str,
        request: str,
        *,
        kind: str = "short",
        options: dict[str, Any] | None = None,
        use_model: bool = False,
    ) -> dict[str, Any]:
        """Build a production brief and save it as ``production.json``."""
        from .director import ProductionDirector

        director = ProductionDirector(self)
        brief = director.brief(
            project_id, request, kind=kind, options=options, use_model=use_model)
        return {"brief": brief, "path": director.save_brief(project_id, brief)}

    # --------------------------------------------------- shared production timeline
    def shared_timeline(
        self,
        project_id: str,
        *,
        workflow_id: str | None = None,
        request: str | None = None,
        kind: str = "short",
        options: dict[str, Any] | None = None,
        use_model: bool = False,
    ) -> dict[str, Any]:
        """Shared edit + production-stage snapshot for a project (Phase 7)."""
        from .production_timeline import SharedProductionTimeline

        return SharedProductionTimeline(self).build(
            project_id, workflow_id=workflow_id, request=request,
            kind=kind, options=options, use_model=use_model)

    def save_shared_timeline(
        self,
        project_id: str,
        *,
        workflow_id: str | None = None,
        request: str | None = None,
        kind: str = "short",
        options: dict[str, Any] | None = None,
        use_model: bool = False,
    ) -> dict[str, Any]:
        """Build a shared timeline and save it as ``production_timeline.json``."""
        from .production_timeline import SharedProductionTimeline

        timeline = SharedProductionTimeline(self)
        snapshot = timeline.build(
            project_id, workflow_id=workflow_id, request=request,
            kind=kind, options=options, use_model=use_model)
        return {"timeline": snapshot,
                "path": timeline.save(project_id, snapshot)}

    # ------------------------------------------------------- character intelligence
    def character_intelligence(
        self,
        project_id: str | None = None,
        *,
        roles: list[Any] | None = None,
        width: int = 1080,
        height: int = 1920,
    ) -> dict[str, Any]:
        """Young Master analysis: palette/motion/placement/pose plan (Phase 8)."""
        from .character_intelligence import CharacterIntelligence

        return CharacterIntelligence(self).analyze(
            project_id, roles=roles, width=width, height=height)

    # ------------------------------------------------------------- shorts pipeline
    def shorts_preflight(
        self,
        project_id: str,
        request: str,
        *,
        options: dict[str, Any] | None = None,
        require_character: bool = True,
        duration: float | None = None,
    ) -> dict[str, Any]:
        """Render preflight/manifest for a short (Phase 9). Read-only."""
        from .shorts_pipeline import ShortsPipeline

        return ShortsPipeline(self).preflight(
            project_id, request, options=options,
            require_character=require_character, duration=duration)

    # ------------------------------------------------------------------ music
    def music_plan(self, request: str = "", **kwargs: Any) -> dict[str, Any]:
        """Deterministic compose plan for an original bed (Phase 10)."""
        from .music_planner import MusicPlanner

        return MusicPlanner(self).plan(request, **kwargs)

    def music_track(self, path: str | Path) -> dict[str, Any]:
        """Measure a WAV and check its provenance manifest (Phase 10)."""
        from .music_planner import MusicPlanner

        return MusicPlanner(self).analyze(path)

    def music_project_report(self, project_id: str) -> dict[str, Any]:
        """Inventory a project's audio assets + generated beds (Phase 10)."""
        from .music_planner import MusicPlanner

        return MusicPlanner(self).project_report(project_id)

    # ------------------------------------------------------------------ learning
    def learning_analysis(self, project_id: str) -> dict[str, Any]:
        """Analyse the saved lesson's coverage/structure (Phase 11)."""
        from .learning import LearningIntelligence

        return LearningIntelligence(self).analyze_project(project_id)

    def learning_preview(self, topic: str, **kwargs: Any) -> dict[str, Any]:
        """Preview a lesson document + coverage analysis, without writing."""
        from .learning import LearningIntelligence

        return LearningIntelligence(self).preview(topic, **kwargs)

    # ------------------------------------------------------------------ architecture
    def architecture_scene(self, spec: dict[str, Any] | None = None) -> dict[str, Any]:
        """Validate/describe a 3D scene spec (Phase 12). Read-only."""
        from .scene_planner import ScenePlanner

        return ScenePlanner(self).describe(spec)

    def architecture_render_plan(self, spec: dict[str, Any] | None = None,
                                 **kwargs: Any) -> dict[str, Any]:
        """Plan an orbit render: cost/duration estimates, no rendering."""
        from .scene_planner import ScenePlanner

        return ScenePlanner(self).plan_render(spec, **kwargs)

    def architecture_analysis(self, project_id: str) -> dict[str, Any]:
        """Audit a project's saved architecture.json (Phase 12)."""
        from .scene_planner import ScenePlanner

        return ScenePlanner(self).analyze_project(project_id)

    def workflows(self, project_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return [w.to_dict() for w in self.engine.list(project_id, limit)]

    def studio_status(self) -> list[dict[str, Any]]:
        return self.studios.describe_all()

    def provider_status(self) -> dict[str, Any]:
        return self.providers.health()

    def provider_registry(self) -> dict[str, Any]:
        """Full provider catalogue/routing/gaps view (Phase 13). Read-only."""
        from .providers.registry import ProviderRegistry

        return ProviderRegistry(self.providers).catalog()

    def provider_routing(self, capability: str) -> dict[str, Any]:
        """What ``select()`` would route a capability to right now."""
        from .providers.registry import ProviderRegistry

        return ProviderRegistry(self.providers).routing(capability)

    # ------------------------------------------------------------ render styles
    def render_backends(self) -> dict[str, Any]:
        """Native/C++/Vork render-backend readiness + style catalogue. Read-only."""
        from .render_backends import render_backend_status

        return render_backend_status()

    def video_styles(self) -> dict[str, Any]:
        """Ported cpp-3d-styles techniques available as ZERO presets. Read-only."""
        from .render_backends import video_styles

        return video_styles()

    # ------------------------------------------------------------------ command center
    def command_center(self, *, limit: int = 20,
                       project_id: str | None = None) -> dict[str, Any]:
        """Unified operator snapshot (Phase 14). Read-only."""
        from .command_center import CommandCenter

        return CommandCenter(self).snapshot(limit=limit, project_id=project_id)

    # ------------------------------------------------------------------ performance
    def performance_report(self, repeats: int = 3) -> dict[str, Any]:
        """Timed operator surfaces vs budgets (Phase 15). Informational."""
        from .performance import PerformanceReport

        return PerformanceReport(self).build(repeats=repeats)

    # ------------------------------------------------------------------ release
    def release_check(self, *, include_performance: bool = False) -> dict[str, Any]:
        """Release readiness gate (Phase 16). Read-only."""
        from .release_check import ReleaseCheck

        return ReleaseCheck(self).check(include_performance=include_performance)

    # ------------------------------------------------------------------ voice
    def speak(
        self, text: str, out_path: str | Path, *, voice: str = "", rate: int | None = None,
    ) -> dict[str, Any]:
        """Synthesise speech to ``out_path`` via the selected TTS provider."""
        provider = self.providers.select("tts")
        result = self.providers.synthesize(text, Path(out_path), voice=voice, rate=rate)
        return {
            "path": str(result),
            "provider": provider.id,
            "voice": getattr(provider, "last_voice", "") or getattr(provider, "voice", ""),
        }

    def transcribe_audio(self, audio_path: str | Path) -> dict[str, Any]:
        """Transcribe audio locally via the selected STT provider."""
        return self.providers.transcribe(Path(audio_path))

    # ------------------------------------------------------------------ doctor
    def doctor(self) -> dict[str, Any]:
        ffmpeg = find_binary("ffmpeg")
        ffprobe = find_binary("ffprobe")
        checks: list[dict[str, Any]] = []

        def check(name: str, ok: bool, detail: str, required: bool = True) -> None:
            checks.append({"check": name, "ok": bool(ok), "detail": detail, "required": required})

        check("ffmpeg", bool(ffmpeg), ffmpeg or "not found on PATH")
        check("ffprobe", bool(ffprobe), ffprobe or "not found on PATH")
        check("numpy", _module("numpy"), _module_detail("numpy"))
        check("pillow", _module("PIL"), _module_detail("PIL"))
        check("yaml", _module("yaml"), _module_detail("yaml"), required=False)
        check("python", sys.version_info >= (3, 11), sys.version.split()[0])
        check("data_dir", self.config.data_dir.exists(), str(self.config.data_dir))
        db_report = self.db.integrity_report()
        check(
            "database",
            bool(db_report["ok"]),
            f"integrity {db_report['integrity']}, schema v{db_report['schema_version']}"
            f"/v{db_report['expected_schema_version']}, {db_report['bytes']} bytes",
        )

        free_gb = 0.0
        try:
            free_gb = round(shutil.disk_usage(self.config.data_dir).free / (1024 ** 3), 2)
        except OSError:
            pass
        check("disk", free_gb >= 2.0, f"{free_gb} GB free", required=False)

        font = Path("C:/Windows/Fonts/impact.ttf")
        check("title_font", font.is_file(), str(font) if font.is_file() else "impact.ttf missing",
              required=False)

        providers = self.providers.health()
        defaults = providers.get("defaults") or {}

        def configured_note(capability: str, ready: list[str]) -> str:
            configured = str(defaults.get(capability) or "")
            if configured and configured not in ready:
                suffix = "; using fallback" if ready else ""
                return f" (configured {configured} unavailable{suffix})"
            return ""

        text_ready_ids = [p["id"] for p in providers["providers"]
                          if p["available"] and "text" in p["capabilities"]]
        check(
            "language_model",
            bool(text_ready_ids),
            ("model available" if text_ready_ids else "offline template planner only")
            + configured_note("text", text_ready_ids),
            required=False,
        )
        for capability, label in (("tts", "text_to_speech"), ("stt", "speech_to_text")):
            ready = [p["id"] for p in providers["providers"]
                     if p["available"] and capability in p["capabilities"]]
            detail = (
                f"{capability} via {', '.join(ready)}" if ready
                else f"no {capability} provider available"
            ) + configured_note(capability, ready)
            check(label, bool(ready), detail, required=False)

        # Storage visibility: renders/pose sheets accumulate silently, so
        # doctor reports where the bytes are (whole data dir + projects).
        data_bytes, data_files = _tree_usage(self.config.data_dir)
        project_sizes = []
        for project in self.projects.list(include_archived=True):
            usage = self.projects.storage(project.id)
            project_sizes.append({
                "id": project.id,
                "name": project.name,
                "bytes": usage["bytes"],
                "files": usage["files"],
            })
        project_sizes.sort(key=lambda item: item["bytes"], reverse=True)
        storage = {
            "data_dir": str(self.config.data_dir),
            "bytes": data_bytes,
            "files": data_files,
            "projects_bytes": sum(item["bytes"] for item in project_sizes),
            "largest_projects": project_sizes[:5],
        }

        required_ok = all(c["ok"] for c in checks if c["required"])
        return {
            "product": PRODUCT_NAME,
            "version": VERSION,
            "credit": BRAND_LINE,
            "ready": required_ok,
            "checks": checks,
            "providers": providers,
            "studios": self.studio_status(),
            "agents": [agent.describe() for agent in self.agents.values()],
            "projects": len(self.projects.list(include_archived=True)),
            "workflows": len(self.engine.list(limit=500)),
            "pending_approvals": len(self.pending_approvals()),
            "database": db_report,
            "data_dir": str(self.config.data_dir),
            "storage": storage,
            "kinds": list(KINDS),
        }

    # ------------------------------------------------------------------ helpers
    def project_detail(self, project_id: str) -> dict[str, Any]:
        project = self.projects.get(project_id)
        return {
            "project": project.to_dict(),
            "assets": [a.to_dict() for a in self.assets.list(project_id)],
            "timeline": self.projects.read_json(project_id, "timeline.json"),
            "workflows": self.workflows(project_id),
            "storage": self.projects.storage(project_id),
        }

    def import_media(self, project_id: str, path: str, **metadata: Any) -> dict[str, Any]:
        source = Path(path)
        if not source.is_file():
            raise NotFound(f"file not found: {source}")
        return self.assets.import_file(project_id, source, **metadata).to_dict()

    # ------------------------------------------------------------------ workflow control (exposed to CLI & web)
    def approve_task(self, task_id: str, note: str = "") -> dict[str, Any]:
        return self.engine.approve(task_id, note=note).to_dict()

    def reject_task(self, task_id: str, note: str = "") -> dict[str, Any]:
        return self.engine.reject(task_id, note=note).to_dict()

    def cancel_workflow(self, workflow_id: str) -> None:
        self.engine.cancel(workflow_id)

    def pause_workflow(self, workflow_id: str) -> None:
        self.engine.pause(workflow_id)

    def resume_workflow(self, workflow_id: str) -> threading.Thread | None:
        return self.engine.resume(workflow_id)

    def approvals(self, workflow_id: str) -> list[dict[str, Any]]:
        return self.engine.approvals(workflow_id)

    def pending_approvals(self) -> list[dict[str, Any]]:
        """Global approvals inbox: every task currently waiting for a human decision."""
        return self.db.query(
            "SELECT t.id AS task_id, t.name AS task_name, t.agent, t.key, "
            "w.id AS workflow_id, w.name AS workflow_name, w.project_id "
            "FROM tasks t JOIN workflows w ON w.id = t.workflow_id "
            "WHERE t.status = ? ORDER BY w.updated_at DESC",
            (str(TaskStatus.WAITING_FOR_APPROVAL),),
        )

    # ------------------------------------------------------------------ assets
    def list_assets(self, project_id: str, kind: str | None = None) -> list[dict[str, Any]]:
        k = AssetKind(kind) if kind else None
        return [a.to_dict() for a in self.assets.list(project_id, kind=k)]

    def verify_assets(self, project_id: str) -> dict[str, Any]:
        return self.assets.verify_project(project_id)

    # ------------------------------------------------------------------ backup
    def backup_project(self, project_id: str, note: str = "") -> str:
        return str(self.projects.backup(project_id, note))

    def backup_database(self) -> str:
        return str(self.projects.backup_database())

    def database_status(self) -> dict[str, Any]:
        """Live database health: integrity, FK, schema version, table counts."""
        return self.db.integrity_report()

    def restore_database(self, source: str | Path) -> dict[str, Any]:
        """Restore the live database from a verified backup (safety copy first)."""
        return self.projects.restore_database(source)

    # ------------------------------------------------------------------ demo
    def run_demo(self) -> dict[str, Any]:
        """Create a demo project, import a synthetic clip, run a short pipeline."""
        project = self.ensure_project("ZERO Demo")
        # Generate a short synthetic clip on the fly
        import tempfile
        import subprocess
        from .core.media import ffmpeg_path

        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "demo_base.mp4"
            subprocess.run([
                ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=30:duration=3",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", str(clip),
            ], check=True, timeout=120)
            self.import_media(project["id"], str(clip), license="owned")

        return self.run(
            project["id"],
            "ZERO 2.0 demo — a 3-second short with character, music, titles and QC",
            kind="short",
            options={
                "duration": 3,
                "publish": False,
                "video": {"title": "ZERO Demo", "captions": [[0.2, 2.4, "ZERO end-to-end demo"]]},
                "character_frames": 30,
            },
            timeout=600,
        )

    # ------------------------------------------------------------------ tutorial
    def create_tutorial(self) -> dict[str, Any]:
        """Produce the narrated ZERO tutorial video in its own project.

        A scripted short made by ZERO itself: hook/lock-in/body/rehook/CTA
        sections narrated with per-role voice direction (SAPI) and heard
        captions (faster-whisper), section template cards, a generated
        palette background, the 3D character composited into the export at
        final quality, and the quality gate applied. Needs the TTS+STT
        providers; raises ``ProviderUnavailable`` otherwise. Re-running
        reuses the project and regenerates its renders deterministically.
        """
        project = self._tutorial_project()
        return self.run(
            project["id"],
            "ZERO tutorial — create your first short in one video",
            kind="short",
            options={
                "publish": False,
                "script": TUTORIAL_SCRIPT,
                "character_frames": 45,
                "video": {"title": "ZERO Tutorial — Your First Short",
                          "category": "TUTORIAL",
                          "palette": "creator_vivid",
                          "background": {"recipe": "shapes", "seed": 7}},
            },
            timeout=1800,
        )

    def _tutorial_project(self) -> dict[str, Any]:
        """The dedicated tutorial project (created on first use)."""
        for project in self.projects.list():
            if project.name == "ZERO Tutorial":
                return project.to_dict()
        return self.create_project(
            "ZERO Tutorial",
            kind="short",
            description="Narrated tutorial video generated by `studio.py tutorial`.")

    @staticmethod
    def _make_tutorial_background(seconds: int = 30) -> Path:
        """Generate the tutorial's animated gradient backdrop with FFmpeg."""
        import subprocess
        import tempfile

        from .core.media import ffmpeg_path

        handle = tempfile.NamedTemporaryFile(
            suffix=".mp4", prefix="zero-tutorial-bg-", delete=False)
        handle.close()
        target = Path(handle.name)
        # Vivid colours only (luminance >110): a dark gradient would trip the
        # quality gate's letterbox detector, which is working as designed.
        gradient = (
            f"gradients=size=720x1280:rate=30:duration={seconds}"
            ":c0=0x2f80ed:c1=0xf2994a:c2=0x27ae60:c3=0xeb5757"
        )
        cmd = [
            ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", gradient,
            "-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate=48000",
            "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "32",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", str(target),
        ]
        try:
            subprocess.run(cmd, check=True, timeout=600)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
            # Older FFmpeg without the gradients source: test pattern fallback.
            cmd[5] = f"testsrc2=size=720x1280:rate=30:duration={seconds}"
            subprocess.run(cmd, check=True, timeout=600)
        return target


def _module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


def _module_detail(name: str) -> str:
    try:
        module = __import__(name)
        return getattr(module, "__version__", "installed")
    except ImportError:
        return "not installed"


def _tree_usage(root: Path) -> tuple[int, int]:
    """Total (bytes, files) under ``root``; unreadable entries are skipped."""
    total = 0
    files = 0
    if not root.exists():
        return 0, 0
    for entry in root.rglob("*"):
        try:
            if entry.is_file():
                total += entry.stat().st_size
                files += 1
        except OSError:
            continue
    return total, files


def open_studio(root: Path | str | None = None) -> ZeroStudio:
    """Convenience for scripts and the web entry point."""
    return ZeroStudio.open(root)


def validate_kind(kind: str) -> str:
    if kind not in KINDS:
        raise ValidationError(f"unknown kind {kind!r}; choose from {KINDS}")
    return kind


__all__ = ["ROOT", "ZeroStudio", "open_studio", "probe", "validate_kind"]
