"""Phase 16 regression tests: release readiness + end-to-end gate.

Verifies the release check passes required gates on the real repository
(version single-source, SBOM, 13 studios/agents, doctor, database, CLI
registry, web routes, CI workflow), fails honestly on a fake root, and
surfaces correctly via CLI/web. The heavyweight pipeline E2Es remain in
the acceptance/scripted suites, which this phase's full-suite run covers.
"""
from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from zero import VERSION
from zero.app import ZeroStudio
from zero.cli import main as cli_main
from zero.errors import ValidationError
from zero.release_check import ReleaseCheck
from zero.web import create_app

_DATA_DIR_VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
                  "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")


class _EnvScrubTestCase(unittest.TestCase):
    def _scrub_env(self) -> None:
        self._saved_env = {k: os.environ.pop(k) for k in _DATA_DIR_VARS if k in os.environ}

    def _restore_env(self) -> None:
        os.environ.update(getattr(self, "_saved_env", {}))


class TestReleaseCheck(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase16 Release Test")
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

    def test_release_ready_on_repo(self):
        report = self.studio.release_check()
        self.assertEqual(report["version"], VERSION)
        self.assertTrue(report["ready_to_release"], report)
        self.assertEqual(report["required_failures"], [])
        names = {c["check"]: c for c in report["checks"]}
        for required in ("version_single_source", "sbom", "studio_count",
                         "agent_count", "doctor", "database", "cli_commands",
                         "web_routes", "ci_workflow"):
            self.assertIn(required, names)
            self.assertTrue(names[required]["ok"], names[required])
        self.assertNotIn("performance", names)

    def test_fake_root_fails_required_checks(self):
        fake_root = Path(self.tmp.name) / "fake-repo"
        fake_root.mkdir()
        report = ReleaseCheck(self.studio, root=fake_root).check()
        self.assertFalse(report["ready_to_release"])
        for name in ("version_single_source", "sbom", "ci_workflow"):
            self.assertIn(name, report["required_failures"])

    def test_include_performance_validation(self):
        with self.assertRaises(ValidationError):
            self.studio.release_check(include_performance="yes")

    def test_web_endpoint(self):
        client = create_app(self.studio, api_token="").test_client()
        ok = client.get("/api/release-check")
        self.assertEqual(ok.status_code, 200)
        self.assertTrue(ok.get_json()["ready_to_release"])
        self.assertEqual(client.get(
            "/api/release-check?performance=maybe").status_code, 400)
        off = client.get("/api/release-check?performance=0")
        self.assertEqual(off.status_code, 200)

    def _run_main(self, argv):
        out = io.StringIO()
        with mock.patch("zero.cli._open",
                        side_effect=lambda: ZeroStudio.open(self.root_path)), \
                contextlib.redirect_stdout(out):
            code = cli_main(argv)
        return code, out.getvalue()

    def test_cli_release_check(self):
        self.studio.close()
        code, out = self._run_main(["release-check"])
        self.assertEqual(code, 0)
        self.assertIn('"ready_to_release": true', out)
        self.assertIn('"sbom"', out)
        self.studio = ZeroStudio.open(self.root_path)


if __name__ == "__main__":
    unittest.main()
