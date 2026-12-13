"""Phase 22 regression tests: Release Check + Performance dashboard cards.

Both read-only operator surfaces existed as critical API routes since
Phases 15/16 but had no dashboard presence. The cards follow the hardened
dashboard patterns (``data-action`` dispatch, ``esc()`` on every value,
no inline handlers) and auto-load beside the Command Center.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from zero.app import ZeroStudio
from zero.release_check import _CRITICAL_ROUTES
from zero.web import create_app

_DATA_DIR_VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
                  "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")


class TestOperatorCards(unittest.TestCase):
    def setUp(self):
        self._saved_env = {k: os.environ.pop(k)
                           for k in _DATA_DIR_VARS if k in os.environ}
        self.tmp = tempfile.TemporaryDirectory()
        self.studio = ZeroStudio.open(Path(self.tmp.name))
        self.client = create_app(self.studio, api_token="").test_client()

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass
        os.environ.update(getattr(self, "_saved_env", {}))

    def test_dashboard_has_operator_card_hooks(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Release Check", html)
        self.assertIn("Performance", html)
        self.assertIn('id="release-check"', html)
        self.assertIn('id="performance"', html)
        self.assertIn('data-action="loadReleaseCheck"', html)
        self.assertIn('data-action="loadPerformance"', html)

    def test_dashboard_js_wires_operator_endpoints(self):
        resp = self.client.get("/dashboard.js")
        self.assertEqual(resp.status_code, 200)
        js = resp.get_data(as_text=True)
        self.assertIn("/api/release-check", js)
        self.assertIn("/api/performance?repeats=1", js)
        self.assertIn("async function loadReleaseCheck", js)
        self.assertIn("async function loadPerformance", js)
        self.assertIn("esc(c.check)", js)
        self.assertIn("esc(o.operation)", js)
        self.assertIn("loadReleaseCheck();loadPerformance();", js)
        # Phase 17 hardening: no inline handlers anywhere.
        self.assertNotIn("onclick", js)
        self.assertNotIn("onclick", self.client.get("/").get_data(as_text=True))

    def test_release_check_endpoint_shape(self):
        resp = self.client.get("/api/release-check")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIn("ready_to_release", data)
        self.assertIn("checks", data)
        names = {c["check"]: c for c in data["checks"]}
        self.assertIn("web_routes", names)
        self.assertTrue(names["web_routes"]["ok"], names["web_routes"])
        for check in data["checks"]:
            self.assertIn("ok", check)
            self.assertIn("detail", check)
            self.assertIn("required", check)

    def test_release_check_performance_param(self):
        ok = self.client.get("/api/release-check?performance=1")
        self.assertEqual(ok.status_code, 200)
        names = {c["check"] for c in ok.get_json()["checks"]}
        self.assertIn("performance", names)
        bad = self.client.get("/api/release-check?performance=bogus")
        self.assertEqual(bad.status_code, 400)

    def test_performance_endpoint_shape(self):
        resp = self.client.get("/api/performance?repeats=1")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIn("within_budgets", data)
        operations = data["operations"]
        self.assertGreater(len(operations), 0)
        names = {op["operation"] for op in operations}
        self.assertIn("doctor", names)
        self.assertIn("render_box_120x120", names)
        self.assertIn(data["slowest"], names)
        for op in operations:
            self.assertIn("median_ms", op)
            self.assertIn("budget_ms", op)
            self.assertIn("ok", op)

    def test_operator_routes_are_critical(self):
        self.assertIn("/api/release-check", _CRITICAL_ROUTES)
        self.assertIn("/api/performance", _CRITICAL_ROUTES)


if __name__ == "__main__":
    unittest.main()
