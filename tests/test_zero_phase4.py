"""Phase 4 regression tests: CI gate script and GitHub workflow config.

Covers the local gate (`tools/run_ci.py`) on synthetic pass/fail/compile-broken
suites (fast, hermetic temp trees) and the remote workflow definition
(`.github/workflows/zero-ci.yml`): triggers, runner, ffmpeg + dependency
install, the fresh-install packaging smoke step, compile and test steps.
The workflow itself cannot execute here (no remote/push from this machine);
its structure is asserted so it cannot silently rot.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "zero-ci.yml"


def _load_run_ci():
    spec = importlib.util.spec_from_file_location(
        "zero_run_ci", ROOT / "tools" / "run_ci.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _synthetic_root(tmp: Path, *, broken_compile: bool = False,
                    failing: bool = False) -> Path:
    root = tmp / "proj"
    (root / "pkg").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    if broken_compile:
        (root / "pkg" / "bad.py").write_text("def broken(:\n", encoding="utf-8")
    else:
        (root / "pkg" / "ok.py").write_text("VALUE = 42\n", encoding="utf-8")
    (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
    body = (
        "import unittest\n"
        "from pkg.ok import VALUE\n\n"
        "class TestTiny(unittest.TestCase):\n"
        "    def test_value(self):\n"
        "        self.assertEqual(VALUE, 42)\n"
        "    def test_second(self):\n"
        f"        self.assert{'False' if failing else 'True'}(True)\n"
    )
    (root / "tests" / "test_tiny.py").write_text(body, encoding="utf-8")
    return root


class TestWorkflowConfig(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))

    def _steps(self):
        return self.doc["jobs"]["test"]["steps"]

    def _run_blocks(self):
        return "\n".join(str(s.get("run", "")) for s in self._steps())

    def test_triggers_cover_push_and_pull_request(self):
        # YAML 1.1 parsers may read the quoted "on" key as boolean True.
        triggers = self.doc.get("on", self.doc.get(True))
        self.assertIsNotNone(triggers, "workflow has no trigger section")
        self.assertIn("push", triggers)
        self.assertIn("pull_request", triggers)

    def test_runs_on_windows_with_python_312(self):
        job = self.doc["jobs"]["test"]
        self.assertEqual(job["runs-on"], "windows-latest")
        setup = [s for s in self._steps()
                 if str(s.get("uses", "")).startswith("actions/setup-python")]
        self.assertTrue(setup, "setup-python step missing")
        self.assertEqual(str(setup[0]["with"]["python-version"]), "3.12")

    def test_install_and_gate_steps_present(self):
        runs = self._run_blocks()
        self.assertIn("choco install ffmpeg", runs)
        self.assertIn("pip install -r requirements.txt", runs)
        self.assertIn("compileall", runs)
        self.assertIn("unittest discover", runs)

    def test_packaging_smoke_step_present(self):
        # The fresh-environment install this offline venv cannot perform.
        runs = self._run_blocks()
        self.assertIn("pip install .", runs)
        self.assertIn("zero-studio version", runs)


class TestRunGate(unittest.TestCase):
    def setUp(self):
        self.run_ci = _load_run_ci()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_passing_suite_gates_green(self):
        root = _synthetic_root(self.root_base)
        report = self.run_ci.run_gate(
            tests_dir=root / "tests", root=root,
            compile_targets=(root / "pkg", root / "tests"))
        self.assertTrue(report["compile"]["ok"], report)
        self.assertTrue(report["tests"]["ok"], report["output_tail"])
        self.assertEqual(report["tests"]["ran"], 2)
        self.assertTrue(report["ok"])

    def test_failing_suite_gates_red_with_tail(self):
        root = _synthetic_root(self.root_base, failing=True)
        report = self.run_ci.run_gate(
            tests_dir=root / "tests", root=root,
            compile_targets=(root / "pkg", root / "tests"))
        self.assertTrue(report["compile"]["ok"])
        self.assertFalse(report["tests"]["ok"])
        self.assertFalse(report["ok"])
        self.assertEqual(report["tests"]["ran"], 2)
        self.assertTrue(any("FAIL" in line for line in report["output_tail"]))

    def test_compile_failure_skips_tests(self):
        root = _synthetic_root(self.root_base, broken_compile=True)
        report = self.run_ci.run_gate(
            tests_dir=root / "tests", root=root,
            compile_targets=(root / "pkg",))
        self.assertFalse(report["compile"]["ok"])
        self.assertIsNone(report["tests"]["ran"])
        self.assertFalse(report["ok"])

    def test_cli_exit_codes_and_report_file(self):
        root = _synthetic_root(self.root_base)
        report_path = self.root_base / "report.json"
        code = self.run_ci.main([
            "--tests-dir", str(root / "tests"), "--root", str(root),
            "--report", str(report_path)])
        self.assertEqual(code, 0)
        data = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertTrue(data["ok"])
        self.assertEqual(data["tests"]["ran"], 2)

        bad = _synthetic_root(self.root_base / "second", failing=True)
        code = self.run_ci.main([
            "--tests-dir", str(bad / "tests"), "--root", str(bad),
            "--report", str(report_path)])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
