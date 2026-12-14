"""Acceptance tests A–G for ZERO — Young Master 3D Studio.

A  Educational video  — user-supplied facts only, captions from the lesson, QC PASS.
B  Shorts             — plan shape, publish approval gate, character validator pair.
C  Music              — standalone original bed: decodes, provenance, deterministic.
D  Character animation — pose sheet renders real geometry; validator PASS/FAIL pair.
E  Architecture viz   — orbit render encodes to MP4 and passes its own quality gate.
F  Multi-agent recovery — crash mid-chain; completed work is not replayed.
G  Offline mode       — full pipeline with no language model; template output only.

Tests that render use tiny synthetic clips and small frame counts so the suite
stays fast enough to run in CI-style loops.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from zero.agents.base import Agent, AgentContext, AgentResult, TaskMessage
from zero.app import ZeroStudio
from zero.core.config import ZeroConfig
from zero.core.db import Database
from zero.core.models import TaskSpec, TaskStatus, WorkflowStatus
from zero.core.assets import AssetLibrary
from zero.core.media import ffmpeg_path, probe
from zero.core.projects import ProjectManager
from zero.core.workflow import WorkflowEngine
from zero.errors import AgentError
from zero.providers import ZeroModelManager
from zero.studios import build_registry as build_studios


def _make_base_clip(path: Path, seconds: int = 3) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc2=size=720x1280:rate=30:duration={seconds}",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=%d" % seconds,
        "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", str(path),
    ], check=True, timeout=180)
    return path


def _make_app(tmp: Path):
    config = ZeroConfig.load(tmp).ensure_dirs()
    db = Database(config.db_path)
    pm = ProjectManager(db, config)
    assets = AssetLibrary(db, pm)
    providers = ZeroModelManager(config)
    studios = build_studios(projects=pm, assets=assets, config=config, providers=providers)
    project = pm.create("Acceptance")
    return config, db, pm, assets, providers, studios, project


class EchoAgent(Agent):
    name = "echo"
    title = "Echo Agent"
    description = "Returns the request."

    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        return AgentResult(output={"echo": msg.request}, summary="echoed")


class FlakyOnceAgent(Agent):
    name = "flakyonce"
    title = "Flaky Once Agent"
    description = "Fails the first call, then succeeds."

    def __init__(self) -> None:
        self._calls = 0

    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        self._calls += 1
        if self._calls == 1:
            raise AgentError("transient failure", recoverable=True)
        return AgentResult(output={"calls": self._calls}, summary="ok after retry")


class TestAcceptanceEducation(unittest.TestCase):
    """A — Educational video: structure from ZERO, facts from the user."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root)
        self.project = self.studio.create_project("Acceptance Education")

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_education_video_completes_with_user_facts_only(self):
        base = _make_base_clip(self.root / "source" / "base.mp4", seconds=10)
        self.studio.import_media(self.project["id"], str(base), license="owned")

        report = self.studio.run(
            self.project["id"],
            "Lesson on tides",
            kind="education",
            options={
                "topic": "Why tides happen",
                "points": ["Tides are caused mainly by the Moon's gravity."],
                "sources": ["https://example.org/tides"],
                "scene_seconds": 3.0,
                "publish": False,
                "character_frames": 15,
            },
            timeout=900,
        )
        wf = report["workflow"]
        self.assertEqual(wf["status"], "Completed", f"workflow ended {wf['status']}: {report.get('errors')}")
        tasks = {t["key"]: t for t in report["tasks"]}
        for key in ("education", "timeline", "character", "music", "video",
                    "animation", "thumbnail", "quality"):
            self.assertEqual(tasks[key]["status"], "Completed", f"{key}: {tasks[key].get('error')}")

        edu = tasks["education"]["output"]
        self.assertEqual(edu["verification"]["facts_supplied_by_user"], 1)
        self.assertEqual(edu["verification"]["sources_linked"], 1)
        captions = edu.get("captions") or []
        caption_text = " ".join(c[2] for c in captions)
        self.assertIn("Moon's gravity", caption_text)

        # Character verified inside the exported pixels; quality gate passed.
        self.assertEqual(tasks["animation"]["output"]["presence"]["verdict"], "PASS")
        self.assertEqual(tasks["quality"]["output"]["verdict"], "PASS")


class TestAcceptanceShortsPlan(unittest.TestCase):
    """B — Shorts: plan shape and the publish approval gate (render covered by e2e)."""

    def test_short_plan_has_approval_gated_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            studio = ZeroStudio.open(Path(tmp))
            try:
                plan = studio.plan("A short about the sea", kind="short")
                by_key = {t["key"]: t for t in plan["tasks"]}
                self.assertIn("publish", by_key)
                self.assertTrue(by_key["publish"]["requires_approval"])
                self.assertIn("animation", by_key["publish"]["depends_on"])
                self.assertIn("quality", by_key["publish"]["depends_on"])
                # The quality gate sits between animation and publish.
                self.assertIn("animation", by_key["quality"]["depends_on"])
            finally:
                studio.close()


class TestAcceptanceMusic(unittest.TestCase):
    """C — Music: standalone original bed with auditable provenance."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root)
        self.project = self.studio.create_project("Acceptance Music")

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_music_workflow_produces_decodable_bed_with_provenance(self):
        report = self.studio.run(
            self.project["id"],
            "calm bed",
            kind="music",
            options={"bpm": 92, "bars": 2, "key": "A", "mode": "minor",
                     "style": "cinematic", "seed": 7},
            timeout=300,
        )
        self.assertEqual(report["workflow"]["status"], "Completed",
                         f"{report.get('errors')}")
        music = report["tasks"][0]["output"]
        wav = Path(music["path"])
        self.assertTrue(wav.is_file())
        self.assertGreater(music["duration"], 1.0)
        provenance = music["provenance"]
        self.assertEqual(provenance["samples"], "none")
        self.assertIn("synthesised locally", provenance["origin"])
        self.assertIn("owned", provenance["license"])
        info = probe(wav)
        self.assertTrue(info["ok"])
        self.assertTrue(info["has_audio"])


class TestAcceptanceCharacter(unittest.TestCase):
    """D — Character animation: real geometry + in-export validator pair."""

    def test_pose_sheet_and_validator_pair(self):
        from zero.character import CharacterSpec, build_character, write_sprite_sheet
        from zero.compositor import overlay_character, validate_character_presence

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = CharacterSpec()
            # Real geometry: the mesh has triangles and animates with phase.
            m0 = build_character(spec, 0.0)
            m1 = build_character(spec, 0.25)
            self.assertGreater(len(m0.triangles), 50)
            self.assertNotEqual(
                [tuple(t.a) for t in m0.triangles[:3]],
                [tuple(t.a) for t in m1.triangles[:3]],
            )

            sprite_dir = root / "sprite"
            manifest = write_sprite_sheet(spec, sprite_dir, frames=6)
            self.assertEqual(manifest["frames"], 6)
            for frame_path in manifest["frame_paths"]:
                self.assertTrue(Path(frame_path).is_file())

            base = _make_base_clip(root / "base.mp4", seconds=2)
            out = root / "composited.mp4"
            overlay_character(base, sprite_dir, out, fps=30)
            self.assertTrue(out.is_file())
            # The exported pixels contain the character…
            presence = validate_character_presence(out, samples=3)
            self.assertTrue(presence["passed"], presence)
            # …and the same check on the un-composited source fails.
            write_manifest = out.parent / "character_overlay.json"
            data = json.loads(write_manifest.read_text(encoding="utf-8"))
            data["output"] = base.name
            write_manifest.write_text(json.dumps(data), encoding="utf-8")
            missing = validate_character_presence(base, samples=2)
            self.assertFalse(missing["passed"])


class TestAcceptanceArchitecture(unittest.TestCase):
    """E — Architecture viz: orbit render encodes and passes its quality gate."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root)
        self.project = self.studio.create_project("Acceptance Architecture")

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_architecture_workflow_renders_orbit_video(self):
        report = self.studio.run(
            self.project["id"],
            "gallery orbit",
            kind="architecture",
            options={"frames": 30, "width": 480, "height": 270, "encode": True},
            timeout=600,
        )
        self.assertEqual(report["workflow"]["status"], "Completed",
                         f"{report.get('errors')}")
        tasks = {t["key"]: t for t in report["tasks"]}
        arch = tasks["architecture"]["output"]
        self.assertGreater(arch["triangles"], 0)
        self.assertEqual(arch["frames"], 30)
        video = Path(arch["video"])
        self.assertTrue(video.is_file())
        info = probe(video)
        self.assertTrue(info["ok"] and info["has_video"])
        self.assertEqual(tasks["quality"]["output"]["verdict"], "PASS")


class TestAcceptanceRecovery(unittest.TestCase):
    """F — Multi-agent recovery: crash mid-chain, completed work not replayed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.config, self.db, self.pm, self.assets, self.providers,
         self.studios, self.project) = _make_app(self.root)
        self.registry = {"echo": EchoAgent(), "flakyonce": FlakyOnceAgent()}
        self.engine = WorkflowEngine(self.db, self.registry, self.config,
                                     self.studios, self.providers, self.pm, self.assets)

    def tearDown(self):
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_crash_recovery_requeues_without_replaying_completed(self):
        specs = [
            TaskSpec(key="a", agent="echo", name="A"),
            TaskSpec(key="b", agent="flakyonce", name="B", depends_on=("a",), max_attempts=3),
            TaskSpec(key="c", agent="echo", name="C", depends_on=("b",)),
        ]
        wid = self.engine.create(self.project.id, "Chain", "req", specs)
        tasks = {t.key: t for t in self.engine.tasks(wid)}
        # Simulate a crash: A finished, B was mid-flight, workflow was Running.
        self.engine._update_task(tasks["a"].id, status=TaskStatus.COMPLETED,
                                 attempts=1, output={"echo": "done"})
        self.engine._update_task(tasks["b"].id, status=TaskStatus.RUNNING, attempts=1)
        self.engine._set_status(wid, WorkflowStatus.RUNNING)

        recovered = self.engine.recover()
        self.assertGreaterEqual(recovered["tasks"], 1)

        after = {t.key: t for t in self.engine.tasks(wid)}
        # Completed work is untouched (no replay); the interrupted task requeues.
        self.assertEqual(after["a"].status, TaskStatus.COMPLETED)
        self.assertEqual(after["a"].attempts, 1)
        self.assertEqual(after["b"].status, TaskStatus.PENDING)
        self.assertEqual(after["c"].status, TaskStatus.PENDING)

        # Resume to completion; B retries once (recoverable) and succeeds.
        self.engine.resume(wid)
        self.assertTrue(self.engine.wait(wid, timeout=20))
        final = {t.key: t for t in self.engine.tasks(wid)}
        self.assertEqual(final["a"].attempts, 1)  # still not replayed
        self.assertEqual(final["b"].status, TaskStatus.COMPLETED)
        self.assertEqual(final["b"].output.get("calls"), 2)
        self.assertEqual(final["c"].status, TaskStatus.COMPLETED)
        self.assertEqual(self.engine.get(wid).status, WorkflowStatus.COMPLETED)


class TestAcceptanceOffline(unittest.TestCase):
    """G — Offline mode: full pipeline, template planning, nothing fabricated."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root)
        # Isolate from any ambient local Ollama server: this class pins the
        # offline/template path, which must behave identically on machines
        # with and without a running Ollama (CI has none; a developer
        # machine may). Pointing the provider at a dead port simulates
        # "no server" deterministically.
        ollama = self.studio.providers.get("ollama")
        if ollama is not None:
            ollama.base_url = "http://127.0.0.1:9"
        self.project = self.studio.create_project("Acceptance Offline")

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_offline_pipeline_uses_template_planner_and_passes(self):
        # Truthful probing: no language model is available on this machine.
        health = self.studio.providers.health()
        by_id = {p["id"]: p for p in health["providers"]}
        self.assertTrue(by_id["offline"]["available"])
        text_available = [p["id"] for p in health["providers"]
                          if p["available"] and "text" in p["capabilities"]]
        self.assertEqual(text_available, [])

        base = _make_base_clip(self.root / "source" / "base.mp4", seconds=3)
        self.studio.import_media(self.project["id"], str(base), license="owned")

        report = self.studio.run(
            self.project["id"],
            "An offline-mode short",
            kind="short",
            options={
                "duration": 3,
                "publish": False,
                "video": {"title": "Offline Demo",
                          "captions": [[0.2, 2.4, "offline and proud"]]},
                "character_frames": 15,
            },
            timeout=900,
        )
        self.assertEqual(report["workflow"]["status"], "Completed",
                         f"{report.get('errors')}")
        tasks = {t["key"]: t for t in report["tasks"]}
        script = tasks["script"]["output"]
        self.assertEqual(script["provider"], "offline-template")
        # Template output declares its placeholders instead of inventing prose.
        scenes = script.get("scenes") or []
        self.assertTrue(scenes)
        self.assertEqual(tasks["animation"]["output"]["presence"]["verdict"], "PASS")
        self.assertEqual(tasks["quality"]["output"]["verdict"], "PASS")


class TestPendingApprovalsInbox(unittest.TestCase):
    """Approvals inbox surfaces: ZeroStudio method, doctor count, web route, CLI."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root)
        self.project = self.studio.create_project("Inbox Test")
        db = self.studio.db
        db.execute(
            "INSERT INTO workflows(id, project_id, name, request, status, plan, error, "
            "created_at, updated_at, started_at, finished_at) "
            "VALUES (?, ?, ?, ?, ?, '{}', '', ?, ?, '', '')",
            ("wfl_inbox", self.project["id"], "Gated WF", "req",
             "WaitingForApproval", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        for task_id, key, status in (
            ("tsk_wait", "publish", "WaitingForApproval"),
            ("tsk_done", "quality", "Completed"),
            ("tsk_pend", "extra", "Pending"),
        ):
            db.execute(
                "INSERT INTO tasks(id, workflow_id, key, agent, name, status, progress, "
                "attempts, max_attempts, requires_approval, depends_on, params, output, "
                "error, summary, warnings, artifacts, started_at, finished_at) "
                "VALUES (?, ?, ?, 'publish', ?, ?, 0, 0, 2, 1, '[]', '{}', '{}', '', '', "
                "'[]', '[]', '', '')",
                (task_id, "wfl_inbox", key, key.title(), status),
            )

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_pending_approvals_lists_only_waiting_tasks(self):
        pending = self.studio.pending_approvals()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["task_id"], "tsk_wait")
        self.assertEqual(pending[0]["workflow_id"], "wfl_inbox")
        self.assertEqual(pending[0]["workflow_name"], "Gated WF")

    def test_doctor_reports_pending_count(self):
        self.assertEqual(self.studio.doctor()["pending_approvals"], 1)

    def test_web_pending_route(self):
        from zero.web.app import create_app

        client = create_app(self.studio).test_client()
        resp = client.get("/api/pending-approvals")
        self.assertEqual(resp.status_code, 200)
        pending = resp.get_json()["pending"]
        self.assertEqual([p["task_id"] for p in pending], ["tsk_wait"])

    def test_cli_has_pending_command(self):
        from zero.cli import build_parser

        parser = build_parser()
        # argparse stores subparsers on the "command" action; parse must not error.
        args = parser.parse_args(["pending"])
        self.assertEqual(args.command, "pending")


if __name__ == "__main__":
    unittest.main()
