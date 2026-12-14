"""Phase 23 regression tests: Character Intelligence dashboard panel.

The panel is a read-only view over the Phase 8 character-intelligence
API: dashboard hooks (project select auto-populated like the timeline
panel, optional pose-role input, Analyse button), JS wiring with escaped
rendering and no inline handlers, endpoint shape/roles/404 behaviour,
and release-check critical-route coverage.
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


class TestCharacterIntelligencePanel(unittest.TestCase):
    def setUp(self):
        self._saved_env = {k: os.environ.pop(k)
                           for k in _DATA_DIR_VARS if k in os.environ}
        self.tmp = tempfile.TemporaryDirectory()
        self.studio = ZeroStudio.open(Path(self.tmp.name))
        self.client = create_app(self.studio, api_token="").test_client()
        project = self.studio.create_project("Character Panel Check")
        self.project_id = project["id"]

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

    def test_dashboard_has_character_panel_hooks(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Character Intelligence", html)
        self.assertIn('id="ci-project"', html)
        self.assertIn('id="ci-roles"', html)
        self.assertIn('id="character-intelligence"', html)
        self.assertIn('data-action="loadCharacterIntelligence"', html)

    def test_dashboard_js_wires_character_endpoint(self):
        resp = self.client.get("/dashboard.js")
        self.assertEqual(resp.status_code, 200)
        js = resp.get_data(as_text=True)
        self.assertIn("/character-intelligence", js)
        self.assertIn("async function loadCharacterIntelligence", js)
        self.assertIn("encodeURIComponent(roles.join(','))", js)
        self.assertIn("getElementById('ci-project')", js)
        self.assertIn("esc(spec.name", js)
        self.assertIn("esc(p.role)", js)
        # Phase 17 hardening: no inline handlers anywhere.
        self.assertNotIn("onclick", js)
        self.assertNotIn("onclick", self.client.get("/").get_data(as_text=True))

    def test_endpoint_shape_for_fresh_project_uses_defaults(self):
        resp = self.client.get(
            f"/api/projects/{self.project_id}/character-intelligence")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["brand"], "Young Master")
        self.assertEqual(data["project_id"], self.project_id)
        self.assertFalse(data["defined"])
        self.assertTrue(data["ready"])
        self.assertIn("jacket", data["spec"]["colors"])
        self.assertTrue(data["placement"]["fits"])
        self.assertIn("preset", data["quality"])

    def test_roles_drive_pose_plan(self):
        resp = self.client.get(
            f"/api/projects/{self.project_id}/character-intelligence",
            query_string={"roles": "hook,body"})
        self.assertEqual(resp.status_code, 200)
        plan = resp.get_json()["pose_plan"]
        self.assertEqual([p["role"] for p in plan], ["hook", "body"])
        for entry in plan:
            self.assertIn("phase", entry)
            self.assertIn("suggestion", entry)

    def test_unknown_project_is_404(self):
        resp = self.client.get(
            "/api/projects/prj_definitely_missing/character-intelligence")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("error", resp.get_json())

    def test_release_check_lists_character_route(self):
        self.assertIn("/api/projects/<project_id>/character-intelligence",
                      _CRITICAL_ROUTES)


if __name__ == "__main__":
    unittest.main()
