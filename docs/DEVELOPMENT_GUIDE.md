# Development Guide — ZERO 2.0

**ZERO — YOUNG MASTER 3D STUDIO** · Created under YoungKush Studio M.A.

## Environment

```powershell
Set-Location "C:\Users\yehud\TOOLS\ZERO"
$env:PYTHONIOENCODING="utf-8"
$py = "..\YoungKushVideoStudio\.venv\Scripts\python.exe"   # Python 3.12.16
```

- The venv has **no pip**. Do not `pip install`; the platform uses only
  numpy / Pillow / PyYAML / Flask + stdlib. If you add a dependency, vendor
  nothing — reconsider.
- System `python` is a broken WindowsApps shim; always use `$py`.

## Adding a studio

1. Create `zero/studios/<name>_studio.py` subclassing `Studio` with
   `id/title/description/capabilities/tools/notes` and a truthful `status()`.
2. Register it in `build_registry()` (`zero/studios/__init__.py`). The
   registry count is asserted by tests (13) — update `test_zero_studios.py`.
3. Keep methods pure-ish: inputs explicit, outputs plain dicts/paths.

## Adding an agent

1. Add a class in `zero/agents/specialists.py` (`name`, `title`,
   `description`, `run(msg, ctx) -> AgentResult`).
2. Read dependency outputs via `msg.dep("key")`; never call other agents.
3. Append to `SPECIALIST_AGENTS`; orchestrator picks it up via `AGENT_NAMES`.
4. For a plan kind that uses it, extend `ZeroOrchestrator._deterministic_plan`.

## Adding a plan kind

- Add the kind to `KINDS`, a branch in `_deterministic_plan`, and a
  `DESCRIPTION`. Validate: unique keys, deps exist, acyclic (engine also
  checks). Add shape tests in `tests/test_zero_studios.py`.

## Database changes

Append a new entry to `MIGRATIONS` in `zero/core/db.py`. Never edit an
applied migration. `schema_version` tracks applied versions.

## Project documents

New per-project JSON files must be added to `PROJECT_DOCUMENTS` in
`zero/core/projects.py` or `write_json` will refuse them (by design).

## Character/validator changes

- Sprite size/placement interact: overlay region must equal sprite size
  exactly, or validator comparisons gain resampling noise.
- Threshold default 0.55 worst-match; measured PASS ≥0.73, FAIL = 0.0.
  Do not lower the threshold to make a broken render "pass".

## Testing conventions

- stdlib `unittest` only. Temp dirs per test; close DBs before cleanup.
- Slow paths (FFmpeg, rendering) are covered by small, fast cases
  (testsrc2 @ ultrafast, 180×320 sprites, 2–3 s clips).
- The e2e test (`test_zero_e2e.py`) is the acceptance gate for pipeline
  wiring changes; run it before touching agents/orchestrator.
