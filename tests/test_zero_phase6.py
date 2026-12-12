"""Phase 6 regression tests: the Production Director brief.

Covers brief structure (phases/studios/expected outputs/approvals from the
planner + Phase 5 contracts), readiness checks against the real machine
(ffmpeg/models/TTS/assets/disk), script summaries, contract blockers on
custom plans, save-as-``production.json`` round-trip, and the CLI/web
surfaces. All state in temp dirs; nothing is executed or rendered.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from zero.agents.contracts import AGENT_CONTRACTS
from zero.app import ZeroStudio
from zero.cli import main as cli_main
from zero.director import AGENT_STUDIOS, ProductionDirector
from zero.errors import NotFound, ValidationError
from zero.web import create_app

_DATA_DIR_VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
                  "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")

VALID_SCRIPT = {
    "sections": [
        {"role": "hook", "narration": "Stop scrolling. This saves your weekends."},
        {"role": "lockin", "narration": "In thirty seconds: plan, film, publish."},
        {"role": "body", "narration": "First, plan the whole video on paper today."},
        {"role": "rehook", "narration": "But step two is where money is saved."},
        {"role": "body", "narration": "Second, film with what you already own."},
        {"role": "closing", "narration": "That is the whole simple system."},
        {"role": "cta", "narration": "Grab the free weekend checklist tonight."},
    ]
}


class _EnvScrubTestCase(unittest.TestCase):
    def _scrub_env(self) -> None:
        self._saved_env = {k: os.environ.pop(k) for k in _DATA_DIR_VARS if k in os.environ}

    def _restore_env(self) -> None:
        os.environ.update(getattr(self, "_saved_env", {}))


class TestDirectorBrief(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase6 Director Test")
        self.pid = self.project["id"]

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass
        self._restore_env()

    def test_agent_studio_map_covers_contracts(self):
        self.assertEqual(set(AGENT_STUDIOS), set(AGENT_CONTRACTS))

    def test_short_brief_phases_approvals_outputs(self):
        brief = self.studio.production_brief(self.pid, "make a short", kind="short")
        _name, specs, _meta = self.studio.orchestrator.plan(
            "make a short", kind="short", options={}, use_model=False)
        self.assertEqual([p["agent"] for p in brief["phases"]],
                         [s.agent for s in specs])
        self.assertEqual([p["key"] for p in brief["phases"]],
                         [s.key for s in specs])
        self.assertIn("publish", brief["approvals"])
        by_key = {p["key"]: p for p in brief["phases"]}
        self.assertEqual(by_key["video"]["studio"], "video")
        self.assertIn("video", by_key["animation"]["expected_outputs"])
        self.assertEqual(brief["goal"]["kind"], "short")
        self.assertEqual(brief["goal"]["project_name"], self.project["name"])
        self.assertEqual(brief["contract_problems"], [])
        self.assertEqual(brief["can_produce"], not brief["blockers"])

    def test_readiness_checks_present_and_asset_warning(self):
        brief = self.studio.production_brief(self.pid, "make a short", kind="short")
        checks = {c["check"]: c for c in brief["readiness"]}
        for name in ("ffmpeg", "model_planner", "disk_space", "video_assets"):
            self.assertIn(name, checks)
        # Fresh project: no imported footage yet — a warning, not a blocker.
        self.assertFalse(checks["video_assets"]["ok"])
        self.assertEqual(checks["video_assets"]["severity"], "warning")
        self.assertEqual(checks["model_planner"]["severity"], "warning")

    def test_all_kinds_contract_clean(self):
        for kind in ("short", "education", "music", "architecture", "character"):
            brief = self.studio.production_brief(
                self.pid, "a request", kind=kind)
            self.assertEqual(brief["contract_problems"], [], kind)
            self.assertTrue(brief["phases"], kind)
            self.assertEqual(brief["can_produce"], not brief["blockers"], kind)

    def test_narration_adds_tts_check(self):
        brief = self.studio.production_brief(
            self.pid, "narrated", kind="short",
            options={"narration_text": "hello world"})
        checks = {c["check"]: c for c in brief["readiness"]}
        self.assertIn("tts_voice", checks)
        self.assertEqual(checks["tts_voice"]["severity"], "required")

    def test_script_summary(self):
        brief = self.studio.production_brief(
            self.pid, "scripted", kind="short", options={"script": VALID_SCRIPT})
        summary = brief["script"]
        self.assertIsNotNone(summary)
        self.assertTrue(summary["valid"], summary)
        self.assertEqual(
            [s["role"] for s in summary["sections"]],
            ["hook", "lockin", "body", "rehook", "body", "closing", "cta"])
        self.assertGreater(summary["total_est_seconds"], 0)

    def test_custom_plan_contract_blockers(self):
        options = {"tasks": [{"key": "anim", "agent": "animation", "name": "Anim"}]}
        brief = self.studio.production_brief(
            self.pid, "broken plan", kind="custom", options=options)
        self.assertTrue(brief["contract_problems"])
        self.assertFalse(brief["can_produce"])
        self.assertTrue(brief["blockers"])

    def test_invalid_inputs(self):
        with self.assertRaises(NotFound):
            self.studio.production_brief("prj_missing", "x")
        with self.assertRaises(ValidationError):
            self.studio.production_brief(self.pid, "   ")
        with self.assertRaises(ValidationError):
            self.studio.production_brief(self.pid, "x", kind="bogus")

    def test_save_brief_roundtrip(self):
        saved = self.studio.save_production_brief(
            self.pid, "make a short", kind="short")
        path = Path(saved["path"])
        self.assertTrue(path.is_file())
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["goal"]["kind"], "short")
        self.assertEqual(len(data["phases"]), len(saved["brief"]["phases"]))
        self.assertEqual(path.name, "production.json")
        self.assertEqual(path.parent, Path(self.project["root"]))

    def test_director_class_directly(self):
        director = ProductionDirector(self.studio)
        brief = director.brief(self.pid, "music bed please", kind="music")
        self.assertEqual([p["agent"] for p in brief["phases"]], ["music"])
        path = director.save_brief(self.pid, brief)
        self.assertTrue(Path(path).is_file())


class TestWebAndCliBrief(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase6 Web/Cli Test")
        self.pid = self.project["id"]

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass
        self._restore_env()

    def test_web_brief_endpoint(self):
        client = create_app(self.studio, api_token="").test_client()
        ok = client.post("/api/production/brief",
                         json={"project_id": self.pid, "request": "a short"})
        self.assertEqual(ok.status_code, 200)
        body = ok.get_json()
        self.assertIn("phases", body)
        self.assertIn("can_produce", body)

        saved = client.post("/api/production/brief", json={
            "project_id": self.pid, "request": "a short", "save": True})
        self.assertEqual(saved.status_code, 201)
        self.assertTrue(Path(saved.get_json()["path"]).is_file())

        self.assertEqual(client.post("/api/production/brief", json={
            "project_id": self.pid, "request": "x", "kind": "bogus"}).status_code, 400)
        self.assertEqual(client.post("/api/production/brief", json={
            "project_id": "prj_missing", "request": "x"}).status_code, 404)
        self.assertEqual(client.post("/api/production/brief", json={
            "project_id": self.pid, "request": "x",
            "use_model": "yes"}).status_code, 400)
        self.assertEqual(client.post("/api/production/brief", json={
            "project_id": self.pid, "request": ""}).status_code, 400)

    def _run_main(self, argv):
        out = io.StringIO()
        with mock.patch("zero.cli._open",
                        side_effect=lambda: ZeroStudio.open(self.root_path)), \
                contextlib.redirect_stdout(out):
            code = cli_main(argv)
        return code, out.getvalue()

    def test_cli_brief_exit_codes_and_save(self):
        self.studio.close()
        code, out = self._run_main(
            ["brief", "make a short", "--project", self.pid])
        self.assertEqual(code, 0)
        self.assertIn('"can_produce": true', out)

        blocker_options = json.dumps(
            {"tasks": [{"key": "anim", "agent": "animation", "name": "Anim"}]})
        code, out = self._run_main([
            "brief", "broken", "--project", self.pid, "--kind", "custom",
            "--options", blocker_options])
        self.assertEqual(code, 1)
        self.assertIn('"can_produce": false', out)
        self.assertIn("contract", out)

        code, out = self._run_main(
            ["brief", "make a short", "--project", self.pid, "--save"])
        self.assertEqual(code, 0)
        self.assertIn('"path"', out)

        self.studio = ZeroStudio.open(self.root_path)
        saved = Path(self.studio.projects.get(self.pid).root) / "production.json"
        self.assertTrue(saved.is_file())


if __name__ == "__main__":
    unittest.main()
