"""Phase 19 regression tests: Production Timeline dashboard panel.

The panel is a read-only view over the Phase 7 shared-timeline API:
dashboard hooks (card, project/workflow inputs, data-action buttons),
JS wiring to ``GET/POST /api/projects/<id>/shared-timeline``, snapshot
persistence, honest error mapping, and release-check route coverage.
No inline handlers: the hardened CSP posture (Phase 17) must hold.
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


class TestTimelinePanel(unittest.TestCase):
    def setUp(self):
        self._saved_env = {k: os.environ.pop(k)
                           for k in _DATA_DIR_VARS if k in os.environ}
        self.tmp = tempfile.TemporaryDirectory()
        self.studio = ZeroStudio.open(Path(self.tmp.name))
        self.client = create_app(self.studio, api_token="").test_client()
        project = self.studio.create_project("Timeline Panel Check")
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

    def test_dashboard_has_timeline_panel_hooks(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Production Timeline", html)
        self.assertIn('id="tl-project"', html)
        self.assertIn('id="tl-workflow"', html)
        self.assertIn('id="timeline"', html)
        self.assertIn('data-action="loadTimeline"', html)
        self.assertIn('data-action="saveTimeline"', html)

    def test_dashboard_js_wires_shared_timeline_endpoint(self):
        resp = self.client.get("/dashboard.js")
        self.assertEqual(resp.status_code, 200)
        js = resp.get_data(as_text=True)
        self.assertIn("/shared-timeline", js)
        self.assertIn("async function loadTimeline", js)
        self.assertIn("async function saveTimeline", js)
        self.assertIn("bar-fill", js)
        self.assertIn("esc(d.project_name", js)
        # Phase 17 hardening: no inline handlers anywhere.
        self.assertNotIn("onclick", js)
        self.assertNotIn("onclick", self.client.get("/").get_data(as_text=True))

    def test_shared_timeline_with_request_builds_stages(self):
        resp = self.client.get(
            f"/api/projects/{self.project_id}/shared-timeline",
            query_string={"request": "Wet night short about rain light",
                          "kind": "short"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["project_id"], self.project_id)
        self.assertGreater(data["summary"]["stage_count"], 0)
        first = data["stages"][0]
        for key in ("key", "name", "agent", "studio", "status",
                    "depends_on", "requires_approval"):
            self.assertIn(key, first)
        self.assertIn("tracks", data["edit"])
        self.assertIn("ok", data["validation"])

    def test_shared_timeline_without_brief_is_empty_but_valid(self):
        resp = self.client.get(
            f"/api/projects/{self.project_id}/shared-timeline")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["source"], "none")
        self.assertEqual(data["stages"], [])
        self.assertEqual(data["summary"]["stage_count"], 0)

    def test_save_shared_timeline_persists_snapshot(self):
        resp = self.client.post(
            f"/api/projects/{self.project_id}/shared-timeline", json={})
        self.assertEqual(resp.status_code, 201)
        body = resp.get_json()
        self.assertTrue(body["path"].endswith("production_timeline.json"))
        self.assertTrue(Path(body["path"]).is_file())
        self.assertEqual(body["timeline"]["project_id"], self.project_id)

    def test_shared_timeline_unknown_workflow_is_404(self):
        resp = self.client.get(
            f"/api/projects/{self.project_id}/shared-timeline",
            query_string={"workflow_id": "wfl_definitely_missing"})
        self.assertEqual(resp.status_code, 404)
        self.assertIn("error", resp.get_json())

    def test_release_check_lists_shared_timeline_route(self):
        self.assertIn("/api/projects/<project_id>/shared-timeline",
                      _CRITICAL_ROUTES)


if __name__ == "__main__":
    unittest.main()
