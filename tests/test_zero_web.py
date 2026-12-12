"""Flask dashboard route tests using Flask's test client (no server needed)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from zero.app import ZeroStudio
from zero.web import create_app


class TestWebRoutes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root)
        self.project = self.studio.create_project("Web Test Project")
        self.app = create_app(self.studio)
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

    def test_index(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"ZERO", r.data)

    def test_api_health(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertTrue(data.get("ok"))

    def test_projects_list(self):
        r = self.client.get("/api/projects")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        projects = data.get("projects", data) if isinstance(data, dict) else data
        self.assertGreaterEqual(len(projects), 1)

    def test_studios_list(self):
        r = self.client.get("/api/studios")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        studios = data.get("studios", data) if isinstance(data, dict) else data
        self.assertEqual(len(studios), 13)

    def test_providers(self):
        r = self.client.get("/api/providers")
        self.assertEqual(r.status_code, 200)
        self.assertIn("providers", r.get_json())

    def test_agents(self):
        r = self.client.get("/api/agents")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        agents = data.get("agents", data) if isinstance(data, dict) else data
        self.assertEqual(len(agents), 13)

    def test_create_project_api(self):
        r = self.client.post("/api/projects", json={"name": "API Created", "kind": "general"})
        self.assertIn(r.status_code, (200, 201))
        if r.status_code == 201:
            self.assertEqual(r.get_json().get("name"), "API Created")

    def test_create_project_requires_name(self):
        r = self.client.post("/api/projects", json={})
        self.assertEqual(r.status_code, 400)

    def test_project_detail(self):
        r = self.client.get(f"/api/projects/{self.project['id']}")
        self.assertEqual(r.status_code, 200)

    def test_project_detail_missing_404(self):
        r = self.client.get("/api/projects/prj_missing_000")
        self.assertEqual(r.status_code, 404)

    def test_unknown_route_404(self):
        r = self.client.get("/this-route-does-not-exist-xyz")
        self.assertEqual(r.status_code, 404)

    def test_plan_submit_workflow(self):
        # Submit an architecture plan (fast: default gallery, no encode heavy path is fine)
        r = self.client.post("/api/workflows", json={
            "project_id": self.project["id"],
            "request": "gallery walkthrough",
            "kind": "architecture",
            "options": {"frames": 6, "width": 320, "height": 180},
        })
        self.assertIn(r.status_code, (200, 202))
        data = r.get_json()
        self.assertIn("workflow_id", data)
        # Wait for the background workflow to finish so tearDown does not race it.
        self.assertTrue(self.studio.engine.wait(data["workflow_id"], timeout=90))


if __name__ == "__main__":
    unittest.main()
