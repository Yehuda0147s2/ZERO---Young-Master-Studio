"""Phase 15 regression tests: performance budgets + renderer optimisation.

Unit tests use an injected fake clock (deterministic median/budget logic).
Integration tests build a real report on a fresh studio, pin the flat
renderer output byte-for-byte (the vectorised pre-pass + flat-colour
shortcut must not change a pixel), and cover CLI/web surfaces.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from zero.app import ZeroStudio
from zero.cli import main as cli_main
from zero.errors import ValidationError
from zero.performance import BUDGETS_MS, PerformanceReport
from zero.render3d import Renderer, box
from zero.web import create_app

_DATA_DIR_VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
                  "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")


class _FakeClock:
    def __init__(self, values):
        self._values = iter(values)

    def __call__(self):
        return next(self._values)


class TestPerformanceUnit(unittest.TestCase):
    def test_measure_median_and_budget(self):
        # Three runs taking 10ms, 20ms, 30ms.
        clock = _FakeClock([0.0, 0.010, 0.010, 0.030, 0.030, 0.060])
        report = PerformanceReport(clock=clock)
        result = report.measure("op", lambda: [1, 2, 3], repeats=3, budget_ms=25.0)
        self.assertEqual(result["median_ms"], 20.0)
        self.assertEqual(result["min_ms"], 10.0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["result_size"], 3)

    def test_measure_over_budget(self):
        clock = _FakeClock([0.0, 0.5])
        report = PerformanceReport(clock=clock)
        result = report.measure("op", lambda: None, repeats=1, budget_ms=100.0)
        self.assertFalse(result["ok"])

    def test_validation(self):
        report = PerformanceReport(clock=_FakeClock([0.0, 0.001] * 4))
        for bad in (0, 11, "three", True, 2.5):
            with self.assertRaises(ValidationError):
                report.measure("op", lambda: None, repeats=bad)
        with self.assertRaises(ValidationError):
            report.measure("op", lambda: None, repeats=1, budget_ms=-1)
        with self.assertRaises(ValidationError):
            PerformanceReport().build()


class TestRendererOptimisation(unittest.TestCase):
    def test_flat_render_pixel_identical_to_baseline(self):
        mesh = box((0, 0, 0), (1.2, 1.6, 1.2), (200, 60, 90))
        img = Renderer(120, 120).render(mesh)
        # Baseline captured before the Phase 15 optimisation: the
        # vectorised pre-pass and flat-colour shortcut change no pixel.
        self.assertEqual(hashlib.sha256(img.tobytes()).hexdigest()[:16],
                         "e6724fa18e44310e")
        self.assertEqual(int(img.sum()), 1380851)
        again = Renderer(120, 120).render(mesh)
        self.assertTrue(np.array_equal(img, again))

    def test_empty_and_smooth_still_render(self):
        from zero.render3d import Mesh

        self.assertEqual(float(Renderer(40, 40).render(Mesh()).max()), 0.0)
        mesh = box((0, 0, 0), (1.0, 1.0, 1.0), (10, 200, 10))
        smooth = Renderer(80, 80, smooth=True).render(mesh)
        self.assertEqual(smooth.shape, (80, 80, 4))
        self.assertGreater((smooth[..., 3] > 16).mean(), 0.01)


class _EnvScrubTestCase(unittest.TestCase):
    def _scrub_env(self) -> None:
        self._saved_env = {k: os.environ.pop(k) for k in _DATA_DIR_VARS if k in os.environ}

    def _restore_env(self) -> None:
        os.environ.update(getattr(self, "_saved_env", {}))


class TestPerformanceIntegration(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase15 Perf Test")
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

    def test_report_shape(self):
        report = self.studio.performance_report(repeats=1)
        names = [op["operation"] for op in report["operations"]]
        self.assertEqual(set(names), set(BUDGETS_MS))
        for op in report["operations"]:
            self.assertGreaterEqual(op["median_ms"], 0.0)
            self.assertEqual(op["budget_ms"], BUDGETS_MS[op["operation"]])
        by_name = {op["operation"]: op for op in report["operations"]}
        self.assertEqual(by_name["studio_status"]["result_size"], 13)
        self.assertEqual(by_name["list_projects"]["result_size"], 1)
        self.assertIn("within_budgets", report)
        self.assertIn(report["slowest"], names)
        with self.assertRaises(ValidationError):
            self.studio.performance_report(repeats=0)

    def test_web_endpoint(self):
        client = create_app(self.studio, api_token="").test_client()
        ok = client.get("/api/performance?repeats=1")
        self.assertEqual(ok.status_code, 200)
        self.assertIn("operations", ok.get_json())
        self.assertEqual(client.get(
            "/api/performance?repeats=five").status_code, 400)
        self.assertEqual(client.get(
            "/api/performance?repeats=99").status_code, 400)

    def _run_main(self, argv):
        out = io.StringIO()
        with mock.patch("zero.cli._open",
                        side_effect=lambda: ZeroStudio.open(self.root_path)), \
                contextlib.redirect_stdout(out):
            code = cli_main(argv)
        return code, out.getvalue()

    def test_cli_perf(self):
        self.studio.close()
        code, out = self._run_main(["perf", "--repeats", "1"])
        self.assertIn(code, (0, 1))  # informational: 1 only if a budget is blown
        self.assertIn('"operations"', out)
        self.assertIn('"within_budgets"', out)
        self.assertIn("render_box_120x120", out)
        self.studio = ZeroStudio.open(self.root_path)


if __name__ == "__main__":
    unittest.main()
