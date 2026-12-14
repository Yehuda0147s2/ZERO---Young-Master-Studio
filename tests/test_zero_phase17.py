"""Post-release hardening regression tests: dashboard CSP without inline.

The dashboard CSS/JS moved out of the HTML into same-origin assets
(/dashboard.css, /dashboard.js) and the API token travels in an escaped
<meta> attribute, so the CSP no longer needs 'unsafe-inline' anywhere —
including JS-generated markup (inline style attributes in templates).
"""
from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path

from zero.app import ZeroStudio
from zero.web import create_app
from zero.web.app import DASHBOARD_CSS, DASHBOARD_HTML, DASHBOARD_JS

_DATA_DIR_VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
                  "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")


class TestDashboardCspHardening(unittest.TestCase):
    def setUp(self):
        self._saved_env = {k: os.environ.pop(k) for k in _DATA_DIR_VARS if k in os.environ}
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

    def test_csp_has_no_inline_allowances(self):
        for path in ("/", "/dashboard.css", "/dashboard.js", "/api/health"):
            csp = self.client.get(path).headers.get("Content-Security-Policy", "")
            self.assertNotIn("unsafe-inline", csp, path)
            self.assertIn("default-src 'self'", csp, path)
        page_csp = self.client.get("/").headers.get("Content-Security-Policy", "")
        self.assertIn("frame-ancestors 'none'", page_csp)
        self.assertIn("form-action 'self'", page_csp)

    def test_assets_served_with_mimetypes(self):
        css = self.client.get("/dashboard.css")
        self.assertEqual(css.status_code, 200)
        self.assertIn("text/css", css.headers.get("Content-Type", ""))
        self.assertIn(".card", css.get_data(as_text=True))
        js = self.client.get("/dashboard.js")
        self.assertEqual(js.status_code, 200)
        self.assertIn("javascript", js.headers.get("Content-Type", ""))
        body = js.get_data(as_text=True)
        self.assertIn("meta[name=", body)  # token read from meta tag
        self.assertIn("data-action", body)

    def test_no_inline_handlers_or_styles_anywhere(self):
        for source in (DASHBOARD_HTML, DASHBOARD_JS):
            self.assertNotIn("onclick=", source)
            self.assertNotIn('style="', source)
        self.assertNotIn("<style", DASHBOARD_HTML)
        page = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("onclick=", page)
        self.assertNotIn('style="', page)
        self.assertIn('<link rel="stylesheet" href="/dashboard.css">', page)
        self.assertIn('<script src="/dashboard.js"></script>', page)

    def test_token_meta_round_trips_through_escaping(self):
        # A token with markup-significant characters is attribute-escaped in
        # the page; browsers decode it back when JS reads .content.
        client = create_app(self.studio, api_token='t"<x>&').test_client()
        page = client.get("/").get_data(as_text=True)
        self.assertIn('content="t&quot;&lt;x&gt;&amp;"', page)
        self.assertNotIn('content="t"<x>"', page)

    def test_env_example_covers_code(self):
        # Every ZERO_* env var read anywhere in zero/ must be documented in
        # .env.example (guards against the old dead-name drift).
        root = Path(__file__).resolve().parents[1]
        example = (root / ".env.example").read_text(encoding="utf-8")
        names: set[str] = set()
        read_re = r'(?:environ\.get\(|getenv\(|_env\()\s*"(ZERO_[A-Z0-9_]+)"'
        for py in (root / "zero").rglob("*.py"):
            names.update(re.findall(read_re,
                                     py.read_text(encoding="utf-8")))
        self.assertTrue(names, "expected ZERO_* env reads in zero/")
        missing = sorted(n for n in names if n not in example)
        self.assertEqual(missing, [], f"undocumented env vars: {missing}")

    def test_dynamic_progress_uses_class_not_inline_style(self):
        self.assertIn("bar-fill", DASHBOARD_JS)
        self.assertIn("data-progress", DASHBOARD_JS)
        self.assertIn(".bar>div", DASHBOARD_CSS)  # .bar-fill is a .bar child
        self.assertIn("el.style.width", DASHBOARD_JS)

    def test_pro_design_system_hooks(self):
        # Pro redesign: tokenised CSS, brand mark + hero, icon card heads
        # with count badges, structured Providers/Doctor rendering.
        for marker in (":root", ".card-head", ".card-ic", ".brand-mark",
                       ".badge", ".hero", "prefers-reduced-motion",
                       ".bar>div"):
            self.assertIn(marker, DASHBOARD_CSS, marker)
        page = self.client.get("/").get_data(as_text=True)
        for marker in ("brand-mark", 'class="hero"', "card-head",
                       'id="projects-count"', 'id="approvals-count"',
                       'id="workflows-count"', 'class="foot"'):
            self.assertIn(marker, page, marker)
        js = self.client.get("/dashboard.js").get_data(as_text=True)
        for marker in ("function fmtBytes", "function setBadge",
                       "largest_projects",
                       "p.available?'available':'unavailable'",
                       "setBadge('projects-count'", "setBadge('approvals-count'"):
            self.assertIn(marker, js, marker)

    def test_friendly_gui_hooks(self):
        # Friendly pass: light/dark theme toggle (persisted), quick-nav
        # chips with anchor targets, helper hints, greeting, and
        # friendly empty states instead of bare "none".
        for marker in ('data-theme="light"', ".quick-actions", ".qa",
                       ".empty", ".hint", "scroll-margin-top"):
            self.assertIn(marker, DASHBOARD_CSS, marker)
        page = self.client.get("/").get_data(as_text=True)
        for marker in ('id="theme-toggle"', 'data-action="toggleTheme"',
                       'id="greeting"', 'class="quick-actions"',
                       'id="projects-card"', 'id="workflow-card"',
                       'id="approvals-card"', 'id="workflows-card"',
                       'id="voice-card"', 'id="timeline-card"',
                       'id="character-card"', 'href="#workflow-card"',
                       'href="#character-card"', 'class="hint"'):
            self.assertIn(marker, page, marker)
        js = self.client.get("/dashboard.js").get_data(as_text=True)
        for marker in ("function toggleTheme", "function applyTheme",
                       "function greet", "zero-theme",
                       "prefers-color-scheme", "No projects yet",
                       "No workflows yet", "All clear", "initTheme();greet();"):
            self.assertIn(marker, js, marker)


if __name__ == "__main__":
    unittest.main()
