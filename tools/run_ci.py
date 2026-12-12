"""Local CI gate for ZERO: compile check + full unittest discover.

Usage (from the repo root, with the project venv interpreter):

    python tools/run_ci.py                    # full gate, writes ci-report.json
    python tools/run_ci.py --tests-dir tests  # explicit suite location

Exit code 0 means the compile step and the whole suite passed; 1 otherwise.
The JSON report (default ``ci-report.json`` in the cwd) records durations,
test counts and the tail of any failure output. This mirrors
``.github/workflows/zero-ci.yml`` so local and remote runs gate on the same
steps; the remote workflow additionally proves a fresh ``pip install .``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
_RAN_RE = re.compile(r"Ran (\d+) test")


def _utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _run(argv: list[str], cwd: Path) -> tuple[int, str]:
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    proc = subprocess.run(
        argv, cwd=str(cwd), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    return proc.returncode, proc.stdout or ""


def run_gate(
    tests_dir: Path,
    root: Path,
    compile_targets: tuple[Path, ...] | None = None,
    tail_lines: int = 40,
) -> dict[str, Any]:
    """Run compileall then unittest discover; return a structured report.

    The test step is skipped when compilation fails (a syntax error would
    only produce a wall of import errors). ``ok`` is True only when both
    steps pass. Never raises for test/compile failures — they are data.
    """
    if compile_targets is None:
        # Default gate targets for the real repo; filtered to what exists so
        # smaller trees (e.g. synthetic fixtures) still compile meaningfully.
        compile_targets = tuple(
            p for p in (root / "zero", root / "processing", root / "tests")
            if p.exists()
        )
    started = _utcnow()
    t0 = time.time()

    compile_start = time.time()
    code, compile_out = _run(
        [sys.executable, "-m", "compileall", "-q"]
        + [str(p) for p in compile_targets],
        cwd=root,
    )
    compile_s = round(time.time() - compile_start, 3)
    compile_ok = code == 0

    tests_ran: int | None = None
    tests_s: float | None = None
    tests_ok = False
    tail: list[str] = []
    if compile_ok:
        test_start = time.time()
        code, out = _run(
            [sys.executable, "-m", "unittest", "discover",
             "-s", str(tests_dir), "-t", str(root)],
            cwd=root,
        )
        tests_s = round(time.time() - test_start, 3)
        tests_ok = code == 0
        match = _RAN_RE.search(out)
        tests_ran = int(match.group(1)) if match else None
        tail = out.strip().splitlines()[-tail_lines:] if out.strip() else []

    return {
        "started_at": started,
        "duration_s": round(time.time() - t0, 3),
        "python": sys.executable,
        "tests_dir": str(tests_dir),
        "compile": {"ok": compile_ok, "duration_s": compile_s},
        "tests": {"ok": tests_ok, "ran": tests_ran, "duration_s": tests_s},
        "output_tail": tail,
        "ok": bool(compile_ok and tests_ok),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ZERO local CI gate")
    parser.add_argument("--tests-dir", default=str(ROOT / "tests"))
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--report", default="ci-report.json")
    args = parser.parse_args(argv)

    report = run_gate(Path(args.tests_dir), Path(args.root))
    tests = report["tests"]
    print(
        f"compile: {'OK' if report['compile']['ok'] else 'FAILED'} "
        f"({report['compile']['duration_s']}s) | "
        f"tests: {'OK' if tests['ok'] else 'FAILED'} "
        f"({tests['ran']} ran, {tests['duration_s']}s)"
    )
    if not report["ok"]:
        print("\n".join(report["output_tail"][-15:]))
    Path(args.report).write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"report written to {args.report}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
