# Tasks — ZERO 2.0.1 programme

Order follows the master directive. A phase starts only after the previous
phase's tests pass; Phases 3–16 stay untouched until Phase 2 is verified.

- [x] **Phase 1 — Repository discovery & baseline**: actual stack inventoried
  (Python + Flask in `ZERO/`, no Express/TypeScript/pyproject existed),
  baseline re-run: 229/229 tests passing.
- [x] **Phase 2 — Security & packaging stabilization**: git checkpoint +
  `zero-2.0.1-stabilization` branch; `pyproject.toml` (version 2.0.1,
  discovery, console script), completed `requirements.txt`, CycloneDX
  `SBOM.json`; CLI subcommand/option allowlists; Flask bridge hardening
  (loopback bind guard, token auth, origin checks, rate limiting, security
  headers, traversal fix, REST validation); dashboard HTML-escaping fix.
  23 regression tests; full suite 252 passing. See `CHANGELOG.md`.
- [x] **Phase 3 — Database integrity & backups**: real migration loop with
  verified pre-migration snapshots, `synchronous=FULL`, integrity reports
  (`db-status`, read-only `db-verify`), verified backup + safety-first
  restore (`restore-db`, CLI-only), doctor integrity check, web
  database endpoints. Live-verified against `studio_data/zero.db`; restore
  proven on temp studios. 15 regression tests; full suite 267 passing.
  Also fixed a pre-existing `ZERO_DATA_DIR` env leak in
  `test_zero_config_db` that made later suites share one scratch DB.
- [x] **Phase 4 — Continuous integration**: local gate `tools/run_ci.py`
  (compile + full suite, JSON report, exit codes) and GitHub Actions
  workflow `.github/workflows/zero-ci.yml` (windows-latest, Python 3.12,
  FFmpeg, requirements install, fresh `pip install .` packaging smoke that
  closes the Phase 2 wheel-build gap in CI, compile, full suite). No git
  remote yet — workflow activates on first push; structure pinned by tests.
  8 regression tests; full suite 275 passing.
- [x] **Phase 5 — Agent orchestration & communication**: `msg.dep` wiring
  pinned as data (`zero/agents/contracts.py`, all 13 agents: provides /
  hard requires / any-of with param escapes / soft requires), enforced at
  workflow creation for known agents (opt-in for unknown), `agent.handoff`
  events (output keys only) per completion, and trace surfaces (engine,
  studio, CLI `trace`, web). 22 regression tests; full suite 297 passing.
- [x] **Phase 6 — Production Director**: advisory `zero/director.py` briefs
  over the existing planner/contracts/providers/assets — phases with
  studio/approval/expected-output annotations, readiness checks
  (FFmpeg/models/TTS/assets/disk), script structure summary, contract
  blockers and `can_produce` verdict, optional `production.json` save;
  studio + CLI `brief` + web surfaces. 12 regression tests; full suite
  309 passing.
- [x] **Phase 7 — Shared production timeline**: `zero/production_timeline.py`
  snapshots compose edit timeline (Timeline Studio read/validate) + brief
  stages (fresh request or saved `production.json`) + live workflow states,
  with mismatch rejection and optional `production_timeline.json` save;
  studio + CLI `shared-timeline` + web surfaces. 11 regression tests; full
  suite 320 passing.
- [x] **Phase 8 — Young Master character intelligence**: read-only
  `zero/character_intelligence.py` analysis (palette/triangles/quality
  preset, motion classes, placement fit + caption safety, per-role pose
  plan, suggestions/`ready`); studio + CLI + web surfaces. 13 regression
  tests; full suite 333 passing.
- [x] **Phase 9 — Video & Shorts pipeline**: read-only `zero/shorts_pipeline.py`
  preflight (toolchain/font, footage presence + duration cover vs narration
  estimates, character readiness, contracts, `ShortSpec` defaults, scripted
  timings, deterministic output name, `can_render` verdict); studio + CLI
  `shorts-preflight` + web surfaces. 8 regression tests; full suite 341 passing.
- [x] **Phase 10 — Music Studio**: `zero/music_planner.py` deterministic
  plans (keyword style mapping, validated BPM/bars, duration/loops), WAV
  measurement + provenance verification, per-project audio report;
  studio + CLI `music-plan`/`music-analyze` + web surfaces (data-dir
  restricted track analysis). 10 regression tests; full suite 351 passing.
- [x] **Phase 11 — Learning Intelligence**: `zero/learning.py` structure-only
  lesson preview (mirrors Education Studio, writes nothing) + coverage
  analysis (facts vs placeholders, sources, quiz, captions, pacing,
  duplicates) with `ready` verdict; studio + CLI + web surfaces.
  11 regression tests; full suite 362 passing.
- [x] **Phase 12 — 3D & Architecture Studio**: `zero/scene_planner.py`
  read-only scene validation (objects/dimensions incl. fallback masking,
  palette/emissive/triangles/camera), render cost plans, saved-build audit
  with triangle-drift detection; studio + CLI `scene-plan`/
  `architecture-analyze` + web surfaces. 13 regression tests; full suite
  375 passing.
- [x] **Phase 13 — Provider Registry**: `zero/providers/registry.py` read-only
  catalogue (providers, per-capability routing mirroring `select()`,
  defaults, summary) + honest capability gaps incl. the offline-only rule;
  studio + CLI `provider-registry` + web surfaces. 7 regression tests;
  full suite 382 passing.
- [x] **Phase 14 — Command Center integration**: `zero/command_center.py`
  unified read-only snapshot (doctor/DB/projects/workflows/approvals/
  providers/studios/events + derived attention), studio + CLI
  `command-center` + web endpoint + dashboard card. 6 regression tests;
  full suite 388 passing.
- [x] **Phase 15 — Performance optimization**: vectorised flat-shading
  pre-pass + flat-colour raster shortcut in `zero/render3d.py`
  (pixel-identical, hash-pinned; smooth path untouched), plus
  `zero/performance.py` timed budgets; studio + CLI `perf` + web surfaces.
  8 regression tests; full suite 396 passing.
- [x] **Phase 16 — End-to-end testing & release**: `zero/release_check.py`
  readiness gate (version/SBOM/13+13/doctor/DB/CLI/web/CI checks, warnings
  for dirty tree, optional perf budgets); studio + CLI `release-check` +
  web surfaces. 5 regression tests; full suite 401 passing. Phases 2-16
  complete.
- [x] **Phase 19 - Production Timeline dashboard panel**: read-only
  dashboard card over the Phase 7 shared-timeline API (project/workflow
  selectors, edit-track bars, validation problems, stages with live
  states, Save snapshot). 7 regression tests; full suite 437 passing.
  GitHub Actions trialed in the same window and taken green on both
  branches (packaging `dynamic=["version"]` fix + two
  environment-honest tests).
- [x] **Phase 20 - Piper TTS provider (code only)**: opt-in `piper_tts`
  provider that activates only with a locally installed piper binary +
  `.onnx` voice (`ZERO_PIPER_BIN`/`ZERO_PIPER_VOICE`); no downloads,
  SAPI remains the default. 9 regression tests; full suite 446 passing.
- [x] **Phase 21 - Scripted education**: structured `script` option for
  `kind="education"` — lesson task plus script task composed by the
  video agent (narration wins voiceover/captions/duration); verified
  end-to-end. 6 regression tests; full suite 452 passing.
- [x] **Phase 22 - Operator dashboard cards**: Release Check +
  Performance cards over the existing Phase 15/16 endpoints (auto-loaded,
  escaped, refreshable). 6 regression tests; full suite 458 passing.
- [x] **Phase 23 - Character Intelligence dashboard panel**: read-only
  card over the Phase 8 API (project select, pose roles, palette,
  placement/motion, pose plan, suggestions). 6 regression tests; full
  suite 464 passing.
