# Testing Guide — ZERO

**ZERO — YOUNG MASTER 3D STUDIO** · Created under YoungKush Studio M.A.

## Run everything

```powershell
Set-Location "C:\Users\yehud\TOOLS\ZERO"
$env:PYTHONIOENCODING="utf-8"
$py = "..\YoungKushVideoStudio\.venv\Scripts\python.exe"
& $py -m unittest discover -s tests -t .      # 163 tests, ~100 s
```

## Suites

| File | Covers |
|---|---|
| `tests/test_zero_config_db.py` | config load/env/save, project create/docs allowlist/backup-restore, utcnow |
| `tests/test_zero_workflow.py` | graph validation (empty/dupes/missing deps/cycles), dependency order, retry, permanent-failure skipping, **approval gate + restart**, reject, cancel, crash recovery |
| `tests/test_zero_providers.py` | health shape, offline refusal to fabricate, capability routing with a fake provider |
| `tests/test_zero_studios.py` | 13-studio registry, asset import/verify, offline story template, education honesty, publish rights/draft flags, orchestrator plan shapes + dep validity, 13-agent registry |
| `tests/test_zero_character.py` | rasteriser shapes, character spec/poses, sprite manifest, **overlay→validator PASS on export and FAIL on un-composited pixels**, quality policy |
| `tests/test_zero_web.py` | Flask test-client routes: index, health, projects CRUD, studios=13, providers, agents=13, 404s, workflow submit |
| `tests/test_zero_e2e.py` | full short pipeline via orchestrator with real FFmpeg; character verified in exported pixels; quality PASS |
| `tests/test_*.py` (legacy) | 1.x pipeline: config, cropper, editor assets, effects, environment, integration, metadata, subtitles, utils (90 tests, unchanged) |

## Acceptance mapping

- **A – educational video**: education plan + `TestStudioRegistry.test_education_no_invented_facts` (structure only; facts/sources user-supplied).
- **B – Shorts**: legacy verified builds + `render_video` via e2e.
- **C – music**: music studio/agent (sample-free + provenance manifest) via CLI smoke and pipeline.
- **D – character animation**: `TestCharacterOverlayEndToEnd` (validator PASS/FAIL) + e2e presence `PASS`.
- **E – architecture viz**: architecture plan/studio; web submit test renders a gallery orbit.
- **F – multi-agent recovery**: workflow retry/approval/cancel/recovery tests.
- **G – offline mode**: offline provider refusal + template story tests; entire suite runs with no model installed.

## Notes

- Tests use tiny inputs (testsrc2 ultrafast, 180×320 sprites, 6-frame
  orbits) so the suite stays near ~100 s. Sequencing renders in parallel in
  tests would only make failures unattributable — execution is sequential
  by design, in product and in tests.
- SQLite WAL + temp-dir teardown can-log `PermissionError` on Windows when a
  background thread is still running; tests that submit work wait for
  completion first (see `test_zero_web`).
