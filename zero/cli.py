"""Command-line interface for ZERO — Young Master 3D Studio.

Examples:
    python studio.py doctor
    python studio.py project create "My Short"
    python studio.py plan --kind short "A vertical short about the sea"
    python studio.py run --project <id> --kind short "A vertical short about the sea"
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import BRAND_LINE, PRODUCT_NAME, VERSION
from .errors import ZeroError

ROOT = Path(__file__).resolve().parents[1]

# Explicit command/option allowlists (Phase 2.0.1). argparse enforces most of
# this at parse time; COMMANDS is also checked in main() so the accepted set
# is auditable in one place and testable without opening the studio.
COMMANDS = (
    "doctor", "providers", "studios", "project", "import", "plan", "approve",
    "reject", "cancel", "pause", "resume", "assets", "backup", "backup-db", "db-status",
    "db-verify", "restore-db", "demo", "tutorial", "run", "status", "workflows", "trace",
    "brief", "shared-timeline", "character-intelligence", "shorts-preflight", "music-plan", "music-analyze", "learning-analyze", "learning-preview", "scene-plan", "architecture-analyze", "provider-registry", "render-backends", "video-styles", "command-center", "perf", "release-check", "pending", "quality", "speak", "transcribe", "character", "web", "version",
)
PROJECT_KINDS = ("general", "short", "education", "music", "architecture", "character")
CAPABILITIES = ("text", "structured", "image", "video", "tts", "stt")
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _bounded_int(label: str, low: int, high: int):
    def _convert(value: str) -> int:
        try:
            number = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{label} must be an integer") from None
        if not (low <= number <= high):
            raise argparse.ArgumentTypeError(
                f"{label} must be between {low} and {high}")
        return number

    return _convert


def _positive_timeout(value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("timeout must be a number") from None
    if not (0 < number <= 86400):
        raise argparse.ArgumentTypeError("timeout must be > 0 and <= 86400 seconds")
    return number


def _loopback_host(value: str) -> str:
    if not value.strip():
        return value  # "" is the parser default meaning "use config"
    if value.strip().lower() in LOOPBACK_HOSTS:
        return value
    if os.environ.get("ZERO_WEB_ALLOW_NONLOCAL"):
        return value
    raise argparse.ArgumentTypeError(
        "web --host must be a loopback address (127.0.0.1, localhost, ::1) "
        "unless ZERO_WEB_ALLOW_NONLOCAL=1 is set")


def _print_json(data: object) -> None:
    print(json.dumps(data, indent=2, default=str))


def _wait_for_workflow(studio: Any, workflow_id: str, timeout: float) -> str:
    """Wait for a background runner thread to leave RUNNING.

    approve/resume restart the workflow on a daemon thread; a CLI
    process that exits (and closes the DB) first would kill that
    thread mid-task and strand the workflow in RUNNING/Pending.
    Block here instead, like ``run`` does. On timeout, pause the
    workflow cleanly so it can be resumed later instead of dying
    with a closed database. Returns the resulting status string.
    """
    if studio.engine.wait(workflow_id, timeout=timeout):
        return str(studio.engine.get(workflow_id).status)
    try:
        studio.engine.pause(workflow_id)
    except Exception:
        pass
    return str(studio.engine.get(workflow_id).status)


def _open():
    from .app import ZeroStudio

    return ZeroStudio.open(ROOT)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zero-studio",
        description=f"{PRODUCT_NAME}\n{BRAND_LINE}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("doctor", help="Check toolchain, providers, studios and data dirs")

    prov = sub.add_parser("providers", help="List model providers and availability")
    prov.add_argument("--capability", default="", choices=CAPABILITIES,
                      help="Filter by capability (text, structured, image, video, tts, stt)")

    preg = sub.add_parser(
        "provider-registry",
        help="Provider catalogue + routing + capability gaps (read-only)")
    preg.add_argument("--capability", default="", choices=CAPABILITIES,
                      help="show routing for one capability instead of the full catalogue")

    sub.add_parser(
        "render-backends",
        help="Native/C++/Vork render-backend readiness + GPU (read-only)")
    sub.add_parser(
        "video-styles",
        help="cpp-3d-styles techniques ported as ZERO character presets (read-only)")

    cc = sub.add_parser(
        "command-center",
        help="Unified operator snapshot: doctor, projects, workflows, approvals, providers (read-only)")
    cc.add_argument("--limit", type=_bounded_int("limit", 1, 100), default=20)
    cc.add_argument("--project", default="", help="limit the snapshot to one project")

    perf = sub.add_parser(
        "perf", help="Time operator surfaces against performance budgets (informational)")
    perf.add_argument("--repeats", type=_bounded_int("repeats", 1, 10), default=3)

    rel = sub.add_parser(
        "release-check", help="Release readiness gate: version, SBOM, counts, doctor, DB, CLI, web, CI")
    rel.add_argument("--performance", action="store_true",
                     help="also time the Phase 15 performance budgets (informational)")

    sub.add_parser("studios", help="List the thirteen studios")

    proj = sub.add_parser("project", help="Create and inspect projects")
    psub = proj.add_subparsers(dest="project_command", required=True)
    create = psub.add_parser("create", help="Create a project")
    create.add_argument("name")
    create.add_argument("--description", default="")
    create.add_argument("--kind", default="general", choices=PROJECT_KINDS)
    psub.add_parser("list", help="List projects")
    show = psub.add_parser("show", help="Show a project (assets, timeline, workflows)")
    show.add_argument("project_id")

    import_cmd = sub.add_parser("import", help="Import a media file into a project")
    import_cmd.add_argument("project_id")
    import_cmd.add_argument("path")
    import_cmd.add_argument("--license", default="")
    import_cmd.add_argument("--creator", default="")

    plan = sub.add_parser("plan", help="Print a workflow plan without running it")
    plan.add_argument("request")
    plan.add_argument("--kind", default="short", choices=["short", "education", "music", "architecture", "character", "custom"])
    plan.add_argument("--options", default="", help="JSON options object")
    plan.add_argument("--use-model", action="store_true", help="Ask a local model for the plan (validated, falls back)")

    approve = sub.add_parser("approve", help="Approve a task awaiting approval")
    approve.add_argument("task_id", help="ID of the task to approve")
    approve.add_argument("--note", default="", help="Optional note for the approval")
    approve.add_argument("--timeout", type=_positive_timeout, default=3600.0,
                         help="seconds to wait for the resumed workflow to settle")

    reject = sub.add_parser("reject", help="Reject a task awaiting approval")
    reject.add_argument("task_id", help="ID of the task to reject")
    reject.add_argument("--note", default="", help="Optional note for the rejection")

    cancel = sub.add_parser("cancel", help="Cancel a running workflow")
    cancel.add_argument("workflow_id", help="ID of the workflow to cancel")

    pause = sub.add_parser("pause", help="Pause a running workflow")
    pause.add_argument("workflow_id", help="ID of the workflow to pause")

    resume = sub.add_parser("resume", help="Resume a paused workflow")
    resume.add_argument("workflow_id", help="ID of the workflow to resume")
    resume.add_argument("--timeout", type=_positive_timeout, default=3600.0,
                        help="seconds to wait for the resumed workflow to settle")

    assets = sub.add_parser("assets", help="List assets in a project")
    assets.add_argument("project_id", help="Project ID")
    assets.add_argument("--kind", default="", help="Asset kind (video, audio, image, etc.)")
    assets.add_argument("--verify", action="store_true", help="Run asset verification")

    backup = sub.add_parser("backup", help="Backup a project")
    backup.add_argument("project_id", help="Project ID")
    backup.add_argument("--note", default="", help="Optional backup note")

    backup_db = sub.add_parser("backup-db", help="Backup the entire ZERO database (verified)")

    db_status = sub.add_parser(
        "db-status", help="Report live database schema version, integrity and table counts")

    db_verify = sub.add_parser(
        "db-verify", help="Verify a database file read-only (default: the live database)")
    db_verify.add_argument("path", nargs="?", default="")

    restore_db = sub.add_parser(
        "restore-db",
        help="Restore the live database from a verified backup (current DB is snapshotted first)")
    restore_db.add_argument("path", help="Verified .db backup file to restore")

    demo = sub.add_parser("demo", help="Run a full demo workflow")

    sub.add_parser(
        "tutorial",
        help="Create the narrated ZERO tutorial video (ZERO makes itself; needs offline TTS+STT)")

    run = sub.add_parser("run", help="Plan and run a workflow to completion")
    run.add_argument("request")
    run.add_argument("--project", required=True, help="Project id")
    run.add_argument("--kind", default="short", choices=["short", "education", "music", "architecture", "character", "custom"])
    run.add_argument("--options", default="", help="JSON options object")
    run.add_argument("--use-model", action="store_true")
    run.add_argument("--timeout", type=_positive_timeout, default=3600.0)

    status = sub.add_parser("status", help="Show a workflow report")
    status.add_argument("workflow_id")

    workflows = sub.add_parser("workflows", help="List workflows")
    workflows.add_argument("--project", default="")

    trace = sub.add_parser(
        "trace", help="Show the agent orchestration trace (communication graph) of a workflow")
    trace.add_argument("workflow_id")

    brief_cmd = sub.add_parser(
        "brief", help="Production Director brief: phases, readiness and blockers for a goal")
    brief_cmd.add_argument("request")
    brief_cmd.add_argument("--project", required=True)
    brief_cmd.add_argument(
        "--kind", default="short",
        choices=["short", "education", "music", "architecture", "character", "custom"])
    brief_cmd.add_argument("--options", default="", help="JSON options object")
    brief_cmd.add_argument("--use-model", action="store_true")
    brief_cmd.add_argument("--save", action="store_true",
                           help="also save the brief as production.json in the project")

    shared_tl = sub.add_parser(
        "shared-timeline",
        help="Shared production timeline: edit timeline + brief stages + workflow states")
    shared_tl.add_argument("project")
    shared_tl.add_argument("--workflow", default="", help="workflow id for live step states")
    shared_tl.add_argument("--request", default="", help="build stages from this goal (fresh brief)")
    shared_tl.add_argument(
        "--kind", default="short",
        choices=["short", "education", "music", "architecture", "character", "custom"])
    shared_tl.add_argument("--options", default="", help="JSON options object")
    shared_tl.add_argument("--save", action="store_true",
                           help="also save production_timeline.json in the project")

    sub.add_parser("pending", help="List tasks awaiting approval (approvals inbox)")

    quality = sub.add_parser("quality", help="Run the Quality Centre on a video")
    quality.add_argument("video")
    quality.add_argument("--character", action="store_true", help="Require the 3D character to be present")
    quality.add_argument("--no-character", action="store_true", help="Do not require the character")
    quality.add_argument("--fps", type=_bounded_int("fps", 0, 240), default=0)

    speak = sub.add_parser("speak", help="Synthesise speech offline (Windows SAPI voices)")
    speak.add_argument("text", help="Text to speak")
    speak.add_argument("--out", required=True, help="Output audio path (.wav, or .mp3/.m4a via FFmpeg)")
    speak.add_argument("--voice", default="", help="Installed SAPI voice name (default: system default)")
    speak.add_argument("--rate", type=_bounded_int("rate", -10, 10), default=None, help="Speaking rate -10..10 (default 0)")

    transcribe = sub.add_parser("transcribe", help="Transcribe audio locally (faster-whisper)")
    transcribe.add_argument("audio", help="Audio file to transcribe")
    transcribe.add_argument("--project", default="", help="Project id: also write SRT/ASS captions into it")

    char = sub.add_parser("character", help="Render the Young Master pose sheet")
    char.add_argument("--project", required=True)
    char.add_argument("--frames", type=_bounded_int("frames", 1, 900), default=30)
    char.add_argument("--width", type=_bounded_int("width", 32, 2160), default=540)
    char.add_argument("--height", type=_bounded_int("height", 32, 2160), default=960)

    charI = sub.add_parser(
        "character-intelligence",
        help="Analyse the Young Master: palette, motion, placement, pose plan (read-only)")
    charI.add_argument("--project", default="", help="project id (default: built-in spec)")
    charI.add_argument("--roles", default="",
                       help="comma-separated script roles, e.g. hook,body,cta")
    charI.add_argument("--width", type=_bounded_int("width", 64, 7680), default=1080)
    charI.add_argument("--height", type=_bounded_int("height", 64, 7680), default=1920)

    shorts = sub.add_parser(
        "shorts-preflight",
        help="Shorts pipeline preflight: toolchain, footage, character, render spec")
    shorts.add_argument("project")
    shorts.add_argument("request")
    shorts.add_argument("--options", default="", help="JSON options object")
    shorts.add_argument("--no-character", action="store_true",
                        help="do not require the Young Master character")
    shorts.add_argument("--duration", type=float, default=0,
                        help="estimated narration seconds (0 = unknown)")

    music_plan = sub.add_parser(
        "music-plan", help="Plan an original music bed (style/BPM/bars/duration estimate)")
    music_plan.add_argument("request", nargs="?", default="")
    music_plan.add_argument("--target", type=float, default=0,
                            help="target seconds to cover (0 = ignore)")
    music_plan.add_argument("--style", default="", choices=["", "cinematic", "lofi", "driving"])
    music_plan.add_argument("--bpm", type=int, default=0)
    music_plan.add_argument("--bars", type=int, default=0)

    music_an = sub.add_parser(
        "music-analyze", help="Measure a WAV and verify its provenance manifest")
    music_an.add_argument("path")

    learn_an = sub.add_parser(
        "learning-analyze", help="Analyse a project's saved lesson coverage (read-only)")
    learn_an.add_argument("project")

    learn_prev = sub.add_parser(
        "learning-preview", help="Preview a lesson + coverage analysis (writes nothing)")
    learn_prev.add_argument("topic")
    learn_prev.add_argument("--points", default="", help="JSON list of user-supplied facts")
    learn_prev.add_argument("--sources", default="", help="JSON list of source strings")
    learn_prev.add_argument("--scene-seconds", type=float, default=8.0)

    scene_plan = sub.add_parser(
        "scene-plan", help="Validate a 3D scene spec and plan its orbit render (read-only)")
    scene_plan.add_argument("--spec", default="", help="JSON scene object (default: Studio Gallery)")
    scene_plan.add_argument("--frames", type=_bounded_int("frames", 1, 900), default=48)
    scene_plan.add_argument("--width", type=_bounded_int("width", 32, 2160), default=640)
    scene_plan.add_argument("--height", type=_bounded_int("height", 32, 2160), default=360)
    scene_plan.add_argument("--fps", type=_bounded_int("fps", 1, 120), default=24)

    arch_an = sub.add_parser(
        "architecture-analyze", help="Audit a project's saved architecture.json")
    arch_an.add_argument("project")

    web = sub.add_parser("web", help="Start the web dashboard")
    web.add_argument("--host", default="", type=_loopback_host)
    web.add_argument("--port", type=_bounded_int("port", 1, 65535), default=0)

    sub.add_parser("version", help="Print version and branding")
    return parser


def _options(raw: str) -> dict:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ZeroError(f"--options must be valid JSON: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ZeroError("--options must be a JSON object")
    return data


def _json_list(raw: str) -> list:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ZeroError(f"expected a JSON list: {exc.msg}") from exc
    if not isinstance(data, list):
        raise ZeroError("expected a JSON list")
    return data


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    if args.command not in COMMANDS:
        # argparse already restricts subcommands; this explicit allowlist
        # check keeps the accepted set auditable and fails closed.
        parser.error(f"unknown command {args.command!r}; choose from: {', '.join(COMMANDS)}")
        return 2

    studio = _open()
    try:
        if args.command == "version":
            print(f"{PRODUCT_NAME} v{VERSION}\n{BRAND_LINE}")
            return 0

        if args.command == "doctor":
            _print_json(studio.doctor())
            return 0 if studio.doctor().get("ready") else 1

        if args.command == "studios":
            _print_json(studio.studio_status())
            return 0

        if args.command == "providers":
            if args.capability:
                _print_json(studio.providers.status_for(args.capability))
            else:
                _print_json(studio.provider_status())
            return 0

        if args.command == "provider-registry":
            if args.capability:
                _print_json(studio.provider_routing(args.capability))
            else:
                _print_json(studio.provider_registry())
            return 0

        if args.command == "render-backends":
            _print_json(studio.render_backends())
            return 0

        if args.command == "video-styles":
            _print_json(studio.video_styles())
            return 0

        if args.command == "command-center":
            _print_json(studio.command_center(
                limit=args.limit, project_id=args.project or None))
            return 0

        if args.command == "perf":
            report = studio.performance_report(repeats=args.repeats)
            _print_json(report)
            return 0 if report["within_budgets"] else 1

        if args.command == "release-check":
            report = studio.release_check(include_performance=args.performance)
            _print_json(report)
            return 0 if report["ready_to_release"] else 1

        if args.command == "project":
            if args.project_command == "create":
                _print_json(studio.create_project(args.name, kind=args.kind,
                                                   description=args.description))
            elif args.project_command == "list":
                _print_json(studio.list_projects())
            elif args.project_command == "show":
                _print_json(studio.project_detail(args.project_id))
            else:
                parser.parse_args(["project", "--help"])
            return 0

        if args.command == "import":
            _print_json(studio.import_media(args.project_id, args.path,
                                             license=args.license, creator=args.creator))
            return 0

        if args.command == "plan":
            plan = studio.plan(args.request, kind=args.kind,
                               options=_options(args.options), use_model=args.use_model)
            _print_json(plan)
            return 0

        if args.command == "approve":
            approved = studio.approve_task(args.task_id, note=args.note)
            # approve() restarts the runner on a daemon thread; wait
            # for it to settle before this process (and its DB close)
            # exits, otherwise the thread dies mid-task.
            _wait_for_workflow(studio, approved["workflow_id"], args.timeout)
            _print_json(studio.engine.task(args.task_id).to_dict())
            return 0

        if args.command == "reject":
            plan = studio.reject_task(args.task_id, note=args.note)
            _print_json(plan)
            return 0

        if args.command == "cancel":
            studio.cancel_workflow(args.workflow_id)
            print(f"workflow {args.workflow_id} cancelled")
            return 0

        if args.command == "pause":
            studio.pause_workflow(args.workflow_id)
            print(f"workflow {args.workflow_id} paused")
            return 0

        if args.command == "resume":
            studio.resume_workflow(args.workflow_id)
            status = _wait_for_workflow(studio, args.workflow_id, args.timeout)
            print(f"workflow {args.workflow_id} resumed ({status})")
            return 0

        if args.command == "assets":
            if args.verify:
                result = studio.verify_assets(args.project_id)
                _print_json(result)
            else:
                assets_list = studio.list_assets(args.project_id, kind=args.kind)
                _print_json(assets_list)
            return 0

        if args.command == "backup":
            archive = studio.backup_project(args.project_id, note=args.note)
            print(f"project {args.project_id} backed up to {archive}")
            return 0

        if args.command == "backup-db":
            archive = studio.backup_database()
            print(f"database backed up (verified) to {archive}")
            return 0

        if args.command == "db-status":
            report = studio.database_status()
            _print_json(report)
            return 0 if report["ok"] else 1

        if args.command == "db-verify":
            from .core.db import verify_database_file

            report = verify_database_file(args.path or studio.config.db_path)
            _print_json(report)
            return 0 if report["ok"] else 1

        if args.command == "restore-db":
            _print_json(studio.restore_database(args.path))
            return 0

        if args.command == "demo":
            report = studio.run_demo()
            _print_json(report)
            return 0

        if args.command == "tutorial":
            report = studio.create_tutorial()
            wf = report["workflow"]
            print(f"tutorial workflow {wf['id']} -> {wf['status']}")
            for task in report["tasks"]:
                line = f"  [{task['status']}] {task['name']}"
                if task.get("summary"):
                    line += f" — {task['summary']}"
                if task.get("error"):
                    line += f" ERROR: {task['error']}"
                print(line)
            _print_json({"workflow_id": wf["id"], "status": wf["status"],
                         "errors": report["errors"]})
            return 0 if wf["status"] == "Completed" else 1

        if args.command == "run":
            report = studio.run(args.project, args.request, kind=args.kind,
                                options=_options(args.options), use_model=args.use_model,
                                timeout=args.timeout)
            wf = report["workflow"]
            print(f"workflow {wf['id']} -> {wf['status']}")
            for task in report["tasks"]:
                line = f"  [{task['status']}] {task['name']}"
                if task.get("summary"):
                    line += f" — {task['summary']}"
                if task.get("error"):
                    line += f" ERROR: {task['error']}"
                print(line)
            _print_json({"workflow_id": wf["id"], "status": wf["status"],
                         "errors": report["errors"]})
            return 0 if wf["status"] == "Completed" else 1

        if args.command == "status":
            _print_json(studio.workflow(args.workflow_id))
            return 0

        if args.command == "workflows":
            pending_count = len(studio.pending_approvals())
            if pending_count:
                print(
                    f"{pending_count} task(s) awaiting approval — "
                    "inspect with: studio.py pending",
                    file=sys.stderr,
                )
            _print_json(studio.workflows(args.project or None))
            return 0

        if args.command == "trace":
            _print_json(studio.orchestration_trace(args.workflow_id))
            return 0

        if args.command == "brief":
            options = _options(args.options)
            if args.save:
                data = studio.save_production_brief(
                    args.project, args.request, kind=args.kind,
                    options=options, use_model=args.use_model)
                _print_json(data)
                return 0 if data["brief"]["can_produce"] else 1
            brief = studio.production_brief(
                args.project, args.request, kind=args.kind,
                options=options, use_model=args.use_model)
            _print_json(brief)
            return 0 if brief["can_produce"] else 1

        if args.command == "shared-timeline":
            options = _options(args.options)
            kwargs = dict(
                workflow_id=args.workflow or None,
                request=args.request or None,
                kind=args.kind, options=options)
            if args.save:
                data = studio.save_shared_timeline(args.project, **kwargs)
                _print_json(data)
                snapshot = data["timeline"]
            else:
                snapshot = studio.shared_timeline(args.project, **kwargs)
                _print_json(snapshot)
            return 0 if snapshot["validation"]["ok"] else 1

        if args.command == "pending":
            _print_json(studio.pending_approvals())
            return 0

        if args.command == "quality":
            from .studios.quality_studio import QualityStudio

            centre = QualityStudio(studio.projects)
            character = None
            if args.character:
                character = True
            elif args.no_character:
                character = False
            _print_json(centre.assess(args.video, character=character,
                                      expected_fps=args.fps or None))
            return 0

        if args.command == "speak":
            _print_json(studio.speak(args.text, args.out, voice=args.voice, rate=args.rate))
            return 0

        if args.command == "transcribe":
            if args.project:
                subtitle_studio = studio.studios.get("subtitle")
                _print_json(subtitle_studio.transcribe(args.project, args.audio))
            else:
                _print_json(studio.transcribe_audio(args.audio))
            return 0

        if args.command == "character":
            char_studio = studio.studios.get("character")
            _print_json(char_studio.render(args.project, frames=args.frames,
                                           width=args.width, height=args.height))
            return 0

        if args.command == "character-intelligence":
            roles = [r.strip() for r in args.roles.split(",") if r.strip()]
            report = studio.character_intelligence(
                args.project or None, roles=roles,
                width=args.width, height=args.height)
            _print_json(report)
            return 0 if report["ready"] else 1

        if args.command == "shorts-preflight":
            report = studio.shorts_preflight(
                args.project, args.request, options=_options(args.options),
                require_character=not args.no_character,
                duration=args.duration or None)
            _print_json(report)
            return 0 if report["can_render"] else 1

        if args.command == "music-plan":
            plan = studio.music_plan(
                args.request,
                target_seconds=args.target or None,
                style=args.style or None,
                bpm=args.bpm or None,
                bars=args.bars or None)
            _print_json(plan)
            return 0

        if args.command == "music-analyze":
            report = studio.music_track(args.path)
            _print_json(report)
            return 0 if report["ready"] else 1

        if args.command == "learning-analyze":
            report = studio.learning_analysis(args.project)
            _print_json(report)
            return 0 if report["ready"] else 1

        if args.command == "learning-preview":
            report = studio.learning_preview(
                args.topic, points=_json_list(args.points),
                sources=_json_list(args.sources),
                scene_seconds=args.scene_seconds)
            _print_json(report)
            return 0 if report["analysis"]["ready"] else 1

        if args.command == "scene-plan":
            spec = _options(args.spec) if args.spec else None
            report = studio.architecture_render_plan(
                spec, frames=args.frames, width=args.width,
                height=args.height, fps=args.fps)
            _print_json(report)
            return 0 if report["ready"] else 1

        if args.command == "architecture-analyze":
            report = studio.architecture_analysis(args.project)
            _print_json(report)
            return 0 if report["ready"] else 1

        if args.command == "web":
            from .web import create_app

            if args.host:
                studio.config.set("host", args.host)
            if args.port:
                studio.config.set("port", args.port)
            host = str(studio.config.get("host", "127.0.0.1"))
            port = int(studio.config.get("port", 8420))
            # Config-file hosts bypass the argparse type check; enforce the
            # same loopback-only rule here before binding anything.
            if host.strip().lower() not in LOOPBACK_HOSTS:
                if not os.environ.get("ZERO_WEB_ALLOW_NONLOCAL"):
                    print(f"error: refusing non-loopback host {host!r} "
                          "(set ZERO_WEB_ALLOW_NONLOCAL=1 to override)", file=sys.stderr)
                    return 2
                if not os.environ.get("ZERO_API_TOKEN"):
                    print("error: non-loopback bind requires ZERO_API_TOKEN", file=sys.stderr)
                    return 2
            app = create_app(studio)
            print(f"{PRODUCT_NAME} dashboard on http://{host}:{port}\n{BRAND_LINE}")
            app.run(host=host, port=port, debug=False, use_reloader=False)
            return 0

        parser.print_help()
        return 2
    except ZeroError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        studio.close()


if __name__ == "__main__":
    raise SystemExit(main())
