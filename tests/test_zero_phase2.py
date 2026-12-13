"""Phase 2.0.1 regression tests: packaging, CLI allowlists, web security.

Covers: pyproject/SBOM/version consistency, package discovery prerequisites,
CLI subcommand + option allowlists (bad values exit 2 at parse time), Flask
bridge token auth / origin checks / rate limiting / security headers,
REST input boundaries, path-traversal hardening, and dashboard escaping.
"""
from __future__ import annotations

import fnmatch
import json
import os
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from zero import VERSION
from zero.app import ZeroStudio
from zero.cli import COMMANDS, _options, build_parser
from zero.errors import ZeroError
from zero.web import create_app

ROOT = Path(__file__).resolve().parents[1]


def _parse(argv):
    return build_parser().parse_args(argv)


class TestPackaging(unittest.TestCase):
    def test_pyproject_version_is_dynamic_from_zero(self):
        data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        dynamic = data["tool"]["setuptools"]["dynamic"]["version"]
        self.assertEqual(dynamic.get("attr"), "zero.VERSION")
        self.assertEqual(VERSION, "2.0.1")
        # PEP 621: a version supplied dynamically must be declared in
        # [project].dynamic, otherwise setuptools/pip reject the build
        # ("project.version field is neither set nor present in the
        # project.dynamic list") — caught by the first real CI run.
        self.assertIn("version", data["project"].get("dynamic") or [])
        self.assertNotIn("version", data["project"])

    def test_pyproject_declares_runtime_dependencies(self):
        data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        deps = " ".join(data["project"]["dependencies"]).lower()
        for name in ("flask", "numpy", "pillow", "pyyaml", "yt-dlp"):
            self.assertIn(name, deps)
        scripts = data["project"].get("scripts") or {}
        self.assertEqual(scripts.get("zero-studio"), "zero.cli:main")

    def test_package_discovery_patterns_cover_real_packages(self):
        data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        include = data["tool"]["setuptools"]["packages"]["find"]["include"]
        dotted = ["zero", "zero.core", "zero.studios", "zero.agents",
                  "zero.providers", "zero.web", "processing"]
        for name in dotted:
            self.assertTrue(any(fnmatch.fnmatch(name, pat) for pat in include),
                            f"{name} not covered by {include}")
            parts = Path(*name.split("."))
            self.assertTrue((ROOT / parts / "__init__.py").is_file(), name)

    def test_requirements_cover_flask_and_numpy(self):
        text = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
        self.assertIn("flask", text)
        self.assertIn("numpy", text)

    def test_sbom_version_and_components_in_sync(self):
        sbom = json.loads((ROOT / "SBOM.json").read_text(encoding="utf-8"))
        self.assertEqual(sbom["bomFormat"], "CycloneDX")
        self.assertEqual(sbom["metadata"]["component"]["version"], VERSION)
        names = {c["name"].lower() for c in sbom["components"]}
        self.assertTrue({"flask", "numpy", "pillow", "pyyaml", "yt-dlp"} <= names, names)
        for component in sbom["components"]:
            self.assertTrue(component["purl"].startswith("pkg:pypi/"), component)


class TestCliAllowlists(unittest.TestCase):
    def assertRejected(self, argv):
        with self.assertRaises(SystemExit) as ctx:
            _parse(argv)
        self.assertEqual(ctx.exception.code, 2, argv)

    def test_command_allowlist_matches_parser(self):
        # Every subcommand the parser accepts is in the explicit allowlist.
        for command in COMMANDS:
            argv = [command]
            if command == "project":
                continue  # requires a subcommand; covered below
            if command in {"plan", "status", "quality"}:
                argv.append("x")
            if command == "run":
                argv += ["x", "--project", "prj_x"]
            if command == "character":
                argv += ["--project", "prj_x"]
            if command == "import":
                argv += ["prj_x", "f.mp4"]
            if command in {"approve", "reject", "cancel", "pause", "resume"}:
                argv.append("tsk_x")
            if command == "assets":
                argv.append("prj_x")
            if command == "backup":
                argv.append("prj_x")
            if command == "restore-db":
                argv.append("backup.db")
            if command == "trace":
                argv.append("wfl_x")
            if command == "brief":
                argv += ["a request", "--project", "prj_x"]
            if command == "shared-timeline":
                argv.append("prj_x")
            if command == "character-intelligence":
                argv.append("--project")
                argv.append("prj_x")
            if command == "shorts-preflight":
                argv += ["prj_x", "a request"]
            if command == "music-plan":
                argv.append("a calm bed")
            if command == "music-analyze":
                argv.append("track.wav")
            if command == "learning-analyze":
                argv.append("prj_x")
            if command == "learning-preview":
                argv.append("a topic")
            if command == "scene-plan":
                argv.append("--frames")
                argv.append("12")
            if command == "architecture-analyze":
                argv.append("prj_x")
            if command == "provider-registry":
                argv.append("--capability")
                argv.append("tts")
            if command == "command-center":
                argv.append("--limit")
                argv.append("5")
            if command == "perf":
                argv.append("--repeats")
                argv.append("1")
            if command == "release-check":
                pass  # bare invocation is valid
            if command == "speak":
                argv += ["hi", "--out", "x.wav"]
            if command == "transcribe":
                argv.append("a.wav")
            args = _parse(argv)  # must not raise
            self.assertEqual(args.command, command)

    def test_unknown_command_and_option_rejected(self):
        self.assertRejected(["bogus-command"])
        self.assertRejected(["doctor", "--bogus-option"])
        self.assertRejected(["project"])
        self.assertRejected(["project", "bogus-subcommand"])

    def test_choice_allowlists(self):
        self.assertRejected(["plan", "x", "--kind", "bogus"])
        self.assertRejected(["run", "x", "--project", "p", "--kind", "bogus"])
        self.assertRejected(["project", "create", "X", "--kind", "bogus"])
        self.assertRejected(["providers", "--capability", "telepathy"])
        self.assertEqual(_parse(["providers", "--capability", "tts"]).capability, "tts")
        self.assertEqual(_parse(["project", "create", "X", "--kind", "short"]).kind, "short")

    def test_numeric_bounds(self):
        self.assertRejected(["character", "--project", "p", "--frames", "0"])
        self.assertRejected(["character", "--project", "p", "--width", "99999"])
        self.assertRejected(["speak", "hi", "--out", "x.wav", "--rate", "99"])
        self.assertRejected(["run", "x", "--project", "p", "--timeout", "-5"])
        self.assertRejected(["web", "--port", "99999"])
        args = _parse(["character", "--project", "p", "--frames", "30"])
        self.assertEqual(args.frames, 30)

    def test_web_host_must_be_loopback(self):
        self.assertRejected(["web", "--host", "0.0.0.0"])
        self.assertRejected(["web", "--host", "192.168.1.50"])
        self.assertEqual(_parse(["web", "--host", "127.0.0.1"]).host, "127.0.0.1")
        with mock.patch.dict(os.environ, {"ZERO_WEB_ALLOW_NONLOCAL": "1"}):
            self.assertEqual(_parse(["web", "--host", "0.0.0.0"]).host, "0.0.0.0")

    def test_options_json_validation(self):
        self.assertEqual(_options(""), {})
        self.assertEqual(_options('{"a": 1}'), {"a": 1})
        with self.assertRaises(ZeroError):
            _options("{not json")
        with self.assertRaises(ZeroError):
            _options("[1, 2, 3]")


class TestWebSecurity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root)
        self.project = self.studio.create_project("Phase2 Web Test")
        # Explicit empty token: auth disabled regardless of developer env.
        self.app = create_app(self.studio, api_token="")
        self.client = self.app.test_client()

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    # ------------------------------------------------------------- headers
    def test_security_headers(self):
        r = self.client.get("/")
        self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(r.headers.get("X-Frame-Options"), "DENY")
        csp = r.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertNotIn("unsafe-inline", csp)
        r2 = self.client.get("/api/health")
        self.assertEqual(r2.headers.get("Cache-Control"), "no-store")

    # ------------------------------------------------------------- auth
    def test_token_required_when_configured(self):
        client = create_app(self.studio, api_token="test-token-123").test_client()
        self.assertEqual(client.get("/api/health").status_code, 200)
        self.assertEqual(client.get("/api/projects").status_code, 401)
        self.assertEqual(
            client.get("/api/projects", headers={"X-Zero-Token": "wrong"}).status_code, 401)
        ok = client.get("/api/projects", headers={"X-Zero-Token": "test-token-123"})
        self.assertEqual(ok.status_code, 200)
        bearer = client.get("/api/projects",
                            headers={"Authorization": "Bearer test-token-123"})
        self.assertEqual(bearer.status_code, 200)

    def test_token_escaped_in_dashboard(self):
        # Token now travels in an html-escaped <meta> attribute (no inline
        # script to break out of); "<" must not survive raw.
        client = create_app(self.studio, api_token="a<b").test_client()
        data = client.get("/").data
        self.assertIn(b"a&lt;b", data)
        self.assertNotIn(b'content="a<b"', data)

    # ------------------------------------------------------------- origin
    def test_cross_origin_post_rejected(self):
        bad = self.client.post("/api/projects", json={"name": "OriginBad"},
                               headers={"Origin": "http://evil.example"})
        self.assertEqual(bad.status_code, 403)
        good = self.client.post("/api/projects", json={"name": "OriginGood"},
                                headers={"Origin": "http://localhost"})
        self.assertEqual(good.status_code, 201)

    # ------------------------------------------------------------- rate limit
    def test_rate_limit(self):
        client = create_app(self.studio, api_token="",
                            rate_limit_per_minute=3).test_client()
        codes = [client.get("/api/health").status_code for _ in range(4)]
        self.assertEqual(codes[:3], [200, 200, 200])
        self.assertEqual(codes[3], 429)

    # ------------------------------------------------------------- REST boundaries
    def test_project_validation(self):
        self.assertEqual(self.client.post(
            "/api/projects", json={"name": "x" * 200}).status_code, 400)
        self.assertEqual(self.client.post(
            "/api/projects", json={"name": "ok", "kind": "bogus"}).status_code, 400)
        self.assertEqual(self.client.post(
            "/api/projects", json={"name": " bad\x01name"}).status_code, 400)

    def test_workflow_validation(self):
        pid = self.project["id"]
        base = {"project_id": pid, "request": "x"}
        self.assertEqual(self.client.post(
            "/api/workflows", json={**base, "kind": "bogus"}).status_code, 400)
        self.assertEqual(self.client.post(
            "/api/workflows", json={**base, "options": [1, 2]}).status_code, 400)
        self.assertEqual(self.client.post(
            "/api/workflows", json={**base, "use_model": "yes"}).status_code, 400)
        self.assertEqual(self.client.post(
            "/api/workflows", json={**base, "request": "x" * 5000}).status_code, 400)

    def test_voice_validation(self):
        pid = self.project["id"]
        self.assertEqual(self.client.post(
            "/api/voice/speak", json={"project_id": pid, "text": ""}).status_code, 400)
        self.assertEqual(self.client.post(
            "/api/voice/speak",
            json={"project_id": pid, "text": "hi", "rate": 99}).status_code, 400)
        self.assertEqual(self.client.post(
            "/api/voice/speak",
            json={"project_id": pid, "text": "hi", "rate": True}).status_code, 400)

    def test_import_boundary(self):
        pid = self.project["id"]
        self.assertEqual(self.client.post(
            f"/api/projects/{pid}/assets/import",
            json={"path": str(Path(__file__))}).status_code, 400)
        self.assertEqual(self.client.post(
            f"/api/projects/{pid}/assets/import",
            json={"path": "/nonexistent/definitely-missing.mp4"}).status_code, 400)

    def test_method_and_unknown_api_routes_are_json(self):
        r = self.client.post("/api/agents", json={})
        self.assertEqual(r.status_code, 405)
        self.assertIn("error", r.get_json())
        r = self.client.get("/api/nope")
        self.assertEqual(r.status_code, 404)
        self.assertIn("error", r.get_json())
        self.assertEqual(self.client.get("/api/events?since=abc").status_code, 400)

    # ------------------------------------------------------------- traversal
    def test_artifact_sibling_prefix_traversal_blocked(self):
        data_dir = Path(self.studio.config.data_dir).resolve()
        evil = data_dir.parent / (data_dir.name + "_evil")
        evil.mkdir(parents=True, exist_ok=True)
        (evil / "secret.txt").write_text("TOPSECRET-MARKER", encoding="utf-8")
        r = self.client.get(f"/artifacts/%2e%2e%2f{evil.name}%2fsecret.txt")
        self.assertEqual(r.status_code, 404)
        self.assertNotIn(b"TOPSECRET-MARKER", r.data)

    # ------------------------------------------------------------- escaping
    def test_dashboard_uses_data_attributes_not_inline_js(self):
        data = self.client.get("/").data
        self.assertNotIn(b"onclick=", data)
        self.assertNotIn(b"<style", data)
        self.assertIn(b"/dashboard.css", data)
        self.assertIn(b"/dashboard.js", data)
        # Dynamic rows are built by the external script via data-* hooks.
        js = self.client.get("/dashboard.js").data
        self.assertNotIn(b'onclick="showWorkflow(', js)
        self.assertNotIn(b'onclick="decide(', js)
        self.assertIn(b"data-wf=", js)
        self.assertIn(b"data-task=", js)
        self.assertIn(b"data-action", js)


if __name__ == "__main__":
    unittest.main()
