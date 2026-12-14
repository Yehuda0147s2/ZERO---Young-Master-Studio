# Project Status — ZERO 2.0

**ZERO — YOUNG MASTER 3D STUDIO** · Created under YoungKush Studio M.A.
Last updated: 2026-12-14

## Summary

ZERO 2.0 is **implemented, wired, and tested**: 474/474 tests pass, including
a full end-to-end pipeline run with the 3D character verified inside the
exported video, dedicated acceptance tests A–G (educational video, Shorts,
music, character animation, architecture viz, multi-agent recovery, offline
mode), a CLI approval-gate run on a real project, offline voice
(Windows SAPI TTS + faster-whisper STT round-trip), and voiceover-led shorts
(narration option → heard-timing captions → narration track in the export,
character validator + quality gate still PASS), and a self-produced narrated
tutorial video (`studio.py tutorial` → `ZERO_Tutorial_First_Short.mp4`, see
`docs/TUTORIAL.md`), scripted Hook→Lock-in→Body→Rehook→Closing→CTA videos
with template cards and generated backgrounds, and the final-quality 3D
character preset (supersampling, smooth shading, specular/rim, contact
shadow); Phase 2.0.1 (branch `zero-2.0.1-stabilization`) hardened packaging,
CLI allowlists and the web bridge (token auth, origin/rate checks, security
headers, REST validation) with regression tests, version aligned at 2.0.1.
The legacy 1.x pipeline is untouched and still green
(90 tests). The web dashboard and CLI both drive the same `ZeroStudio`
container.

## Inspected

- Workspace/toolchain reality (probed, not assumed): Python 3.12.16 venv
  (no pip), numpy/Pillow/PyYAML/Flask present, FFmpeg 8.0 present;
  Blender/Android/Rust/Go/cmake/requests/pydantic/torch absent.
- Existing 1.x engine + verified builds (synthetic, Pexels, Wikimedia CC).
- `YoungKushVideoStudio/zero_mode/` reference design (mined, not modified).

## Implemented

- **Core**: config (JSON + env), SQLite DB (WAL, migrations, events),
  project manager (allowlisted docs, backup/restore), asset library
  (hash-dedupe import, verify), workflow engine (deps, retry, approvals,
  pause/resume/cancel, crash recovery).
- **Rendering**: owned numpy 3D rasteriser, Young Master character + pose
  sheets, FFmpeg compositor with per-export pixel validator, vertical video
  renderer (reusing 1.x title/ASS builders), procedural music with
  provenance, architecture orbit renderer, Quality Centre.
- **Platform**: 13 studios, 13 agents, deterministic orchestrator
  (optional validated model plans), provider manager (Ollama /
  OpenAI-compatible / llama.cpp / offline-refusing), Flask dashboard + API +
  SSE, CLI (`studio.py`).
- **Upgrades (2026-12-12)**: complete CLI (`approve`, `reject`, `cancel`,
  `pause`, `resume`, `assets` + `--verify`, `backup`, `backup-db`, `demo`,
  `pending`); dashboard v2 (global approvals inbox at
  `/api/pending-approvals`, workflow detail view with task
  progress/artifacts/errors, task detail API, SSE live event log with
  auto-refresh); persisted sidecar captions (`.srt` written next to every
  rendered short and copied alongside the character composite, plus optional
  soft-subtitle embedding); architecture quality gate now checks the
  requested render size.
- **Voice (2026-12-12)**: real offline providers — Windows SAPI TTS
  (`windows_sapi`, system voices only, no cloning) and faster-whisper STT
  (`faster_whisper`, cached-model only unless `ZERO_STT_ALLOW_DOWNLOAD=1`) —
  wired through the provider manager, `StoryStudio.narrate`,
  `SubtitleStudio.transcribe`, CLI `speak`/`transcribe`, web
  `/api/voice/speak|transcribe`, and doctor `text_to_speech`/`speech_to_text`
  checks. Proven by a synthesise-to-transcribe round-trip test and a CLI run on
  the first-project demo (narration WAV to transcript SRT/ASS in-project).
- **Voiceover shorts (2026-12-12)**: `narration_text` / `narration_audio`
  options on `kind="short"` — the script task synthesises narration (SAPI)
  and transcribes it (faster-whisper) via
  `StoryStudio.narrate_with_captions`, the video task burns captions with
  the timings actually heard (clamped to the clip) and renders the narration
  as the voice track (`ShortSpec.voiceover`, padded/trimmed to duration,
  mixed under the music bed when present, source audio replaced). Duration
  defaults to the narration length. Non-short kinds reject narration
  options, model plans are skipped when narration is requested (never
  silently dropped), and default plans are unchanged.
- **Tutorial video + asset-verify fix (2026-12-12)**: `studio.py tutorial`
  produces a narrated tutorial short in a dedicated `ZERO Tutorial` project
  (FFmpeg gradient backdrop, SAPI narration, heard-timing captions, character
  composite, quality PASS 100/100; workflow `wfl_3e8efbf948`). Companion guide
  in `docs/TUTORIAL.md`; deliverable copied to
  `ZERO_Tutorial_First_Short.mp4` (+ sidecar SRT). Also fixed
  `assets --verify`: studio-generated files under `assets/music|character/`
  are now reported as `generated_files`, not orphans (live demo project:
  orphans 17 → 0, 34 generated files recognised).
- **Scripted videos + design system (2026-12-12)**: structured `script`
  option for `kind="short"` (`zero/scripting.py`): hook/lockin/body/rehook/
  closing/cta sections validated (placeholders rejected, CTA lead-magnet
  alignment warned), narrated per section with role voice profiles (rate
  offset, pause, gain) via `StoryStudio.narrate_script`, heard captions
  assembled on one timeline (estimated timings flagged when STT has nothing).
  Template cards (`zero/templates.py`, token palettes in `zero/theming.py`)
  render hook/lock-in/rehook/closing/CTA overlays timed to section
  boundaries; generated backgrounds (`zero/backgrounds.py`: gradient/shapes/
  photo-blur, native 1080×1920, slow-pan animation, bar-detector edge-guard)
  via `video.background`/`video.palette` options. Character final preset
  (default): 2× supersampling, smooth normals, specular + rim + fill light,
  contact shadow (`character_quality="draft"` restores the fast flat look).
  Tutorial regenerated as a 7-section scripted short (38.3 s, presence PASS,
  quality 100/100, workflow `wfl_03b159989b`).
- **Phase 2.0.1 stabilization (2026-12-12, branch `zero-2.0.1-stabilization`)**:
  git checkpoint `966f648` on `main` (this directory was previously
  unversioned; runtime data, local `config.yaml`, large CC clips and logs are
  git-ignored — files preserved on disk, never deleted). Packaging:
  `pyproject.toml` (version dynamic from `zero.VERSION` = 2.0.1, `zero` +
  `processing` discovery, `zero-studio` console script), `requirements.txt`
  now declares Flask + numpy, CycloneDX `SBOM.json` generated from installed
  versions (`tools/make_sbom.py`), `studio.py` executable bit in git. Web
  bridge (`zero/web/app.py`): optional `ZERO_API_TOKEN` auth (header, Bearer,
  SSE query token), foreign-`Origin` mutating-request rejection, per-IP rate
  limiting (429), security headers (CSP, nosniff, frame-deny, referrer,
  no-store on API), JSON 404/405/413, sanitized 500s (logged server-side),
  loopback bind guard in `main()` and the CLI, sibling-prefix traversal fixed
  via `Path.is_relative_to`, REST validation (project kinds/name limits,
  workflow kind/options/`use_model` types, speak text/rate, import
  path+extension allowlist, `since` parsing). Dashboard: inline-`onclick`
  JS-string interpolation replaced with data attributes + event delegation
  (the entity-decoding breakout is closed); brand/token embedding escaped as
  a JSON literal with `<` neutralised. CLI: explicit `COMMANDS` allowlist,
  `choices` for kinds/capabilities, bounded numeric options, loopback-only
  `--host`, `--options` JSON errors surfaced as clean `ZeroError`. Honest
  limit: this venv has no pip/setuptools, so installability is verified at
  metadata/discovery level here, not by building a wheel on this machine.
- **Phase 3 database integrity & backups (2026-12-12, same branch)**: real
  migration loop (each `MIGRATIONS` entry applied once, version row in the
  same batch; previously migration 1 re-ran unconditionally), verified
  pre-migration snapshot (`backups/*-pre-migration-*.db`) before pending
  migrations touch a data-bearing DB, `PRAGMA synchronous=FULL`,
  `Database.integrity_report()` (integrity_check, foreign_key_check, schema
  version, per-table counts) and read-only `verify_database_file()` (backs
  are verified after creation — a bad backup is deleted and reported, never
  silently kept), verified `restore_from()` with a pre-restore safety
  snapshot and rollback on swap failure. Wired into `doctor` (integrity
  check + embedded `database` report), CLI `db-status` / `db-verify` /
  `restore-db` (restore is CLI-only by design), `GET /api/database` +
  `POST /api/database/backup`. Live proof: `studio.py db-status` ok,
  `backup-db` produced a verified backup with identical table counts
  (3 projects / 6 workflows / 42 tasks / 181 events); restore itself was
  exercised on temp studios, not over the live DB. Also fixed a pre-existing
  `ZERO_DATA_DIR` env leak in `test_zero_config_db` that made all later
  suites share one scratch DB (counts 15/18 vs 1/2) — leak fixed and
  Phase 3 studio tests now scrub data-dir env vars defensively.
- **Phase 4 continuous integration (2026-12-12, same branch)**: local gate
  `tools/run_ci.py` (compileall + full `unittest discover`, JSON
  `ci-report.json`, exit 0/1) mirroring a new GitHub Actions workflow
  `.github/workflows/zero-ci.yml` (windows-latest, Python 3.12, FFmpeg via
  Chocolatey, `pip install -r requirements.txt`, and a fresh-install
  packaging smoke step — `pip install .` + `zero-studio version` — that the
  offline dev venv cannot perform; this closes the Phase 2 "no wheel build"
  honesty gap in CI). Voice/STT tests skip honestly in CI without
  faster-whisper. No git remote exists yet, so the workflow first runs when
  the branch is pushed; its structure is pinned by regression tests.
- **Phase 5 agent orchestration & communication (2026-12-12, same branch)**:
  `zero/agents/contracts.py` pins the previously implicit `msg.dep` wiring
  as data for all 13 agents — declared `provides`, hard `requires` /
  `requires_any_of` (with `msg.params` escapes), and documented
  `soft_requires` — derived from the specialists' actual reads. The engine
  enforces contracts at `create()` for known agents (unknown test doubles
  skipped); every deterministic planner kind validates clean. Each task
  completion emits an `agent.handoff` event (producer output KEYS only,
  never values, plus consumer task keys), and `engine.trace()` /
  `studio.orchestration_trace()` / CLI `trace` /
  `GET /api/workflows/<id>/trace` expose declared-vs-observed graphs.
  Environment note: drive C: reached 0 bytes free from sibling-project
  renders under `TOOLS/output/`; the user approved deleting
  `rea-video-gta6-cheats` (4.1 GB) to unblock testing — ZERO data untouched.
- **Phase 6 Production Director (2026-12-12, same branch)**: additive
  pre-production layer (`zero/director.py`) over the deterministic planner,
  Phase 5 contracts, provider manager and asset registry. A brief reports
  plan phases (agent→studio, dependencies, approval gates, declared
  `expected_outputs`), readiness checks (FFmpeg, model planner, TTS when
  narrated, project video assets, disk headroom), structured-script
  structure/durations, contract problems and a `can_produce` verdict without
  executing anything. Briefs can be saved as the allowlisted project
  document `production.json`. Surfaced via `ProductionDirector`,
  `ZeroStudio.production_brief()` / `save_production_brief()`, CLI `brief`,
  and `POST /api/production/brief`.
- **Phase 7 shared production timeline (2026-12-12, same branch)**:
  `zero/production_timeline.py` composes one project-level snapshot every
  studio can read — the edit timeline (`timeline.json` tracks/clips/duration/
  markers + Timeline Studio validation), production stages (fresh Phase 6
  brief from a request, or the saved `production.json`), and live workflow
  step states when a workflow id is supplied (project mismatch rejected).
  Read-only; `save()` persists allowlisted `production_timeline.json`
  (count 12). Surfaced via `studio.shared_timeline()` /
  `save_shared_timeline()`, CLI `shared-timeline`, and
  `GET|POST /api/projects/<id>/shared-timeline`.
- **Phase 8 Young Master character intelligence (2026-12-12, same branch)**:
  `zero/character_intelligence.py` analyses the current spec read-only —
  palette/colours, triangle count, quality-preset match (draft/final/custom),
  stride/bob motion classes, default composite region fit + caption-band
  safety for a target frame, camera defaults, and a deterministic pose plan
  per script role — with suggestions and a `ready` verdict. Rendering and
  exported-presence proof stay with Character Studio/compositor. Surfaced
  via `studio.character_intelligence()`, CLI `character-intelligence`, and
  `GET /api/projects/<id>/character-intelligence`.
- **Phase 9 Video & Shorts pipeline (2026-12-12, same branch)**:
  `zero/shorts_pipeline.py` adds a read-only render preflight over the
  existing pipeline — FFmpeg/FFprobe/font checks, footage presence and
  duration-vs-narration cover (script estimates or explicit duration),
  Phase 8 character readiness, contract validation, the `ShortSpec`
  defaults (1080×1920/30/CRF 20), scripted section timings, deterministic
  output naming, and a `can_render` verdict. Surfaced via
  `studio.shorts_preflight()`, CLI `shorts-preflight`, and
  `POST /api/projects/<id>/shorts/preflight`.
- **Phase 10 Music Studio (2026-12-12, same branch)**: `zero/music_planner.py`
  adds planning/analysis over the sample-free synthesis engine — deterministic
  keyword style recommendation (cinematic/lofi/driving), BPM/bar validation,
  duration and target-loop math, WAV measurement (channels/rate/duration/
  peak dBFS) with provenance-manifest verification, and a per-project audio
  report (assets + generated beds, verified counts). Unverified tracks are
  reported, never upgraded. Surfaced via `studio.music_plan()` /
  `music_track()` / `music_project_report()`, CLI `music-plan` /
  `music-analyze`, and `POST /api/music/plan`, `GET /api/music/track`
  (data-dir restricted), `GET /api/projects/<id>/music/report`.
- **Phase 11 Learning Intelligence (2026-12-12, same branch)**:
  `zero/learning.py` audits lesson structure without ever generating facts —
  previews mirror `EducationStudio.lesson` scene-for-scene in memory (no
  write), and analysis reports fact vs placeholder scenes, sources, quiz,
  caption coverage, pacing and duplicates as problems/warnings with a
  `ready` verdict. Surfaced via `studio.learning_preview()` /
  `learning_analysis()`, CLI `learning-preview` / `learning-analyze`, and
  `POST /api/learning/preview`, `GET /api/projects/<id>/learning`.
- **Phase 12 3D & Architecture Studio (2026-12-12, same branch)**:
  `zero/scene_planner.py` validates scene descriptions read-only — object
  vectors/sizes, requested dimensions (checked before the gallery fallback
  can mask them), palette/emissive inventory, built-mesh triangle count,
  orbit camera — and plans renders (frames/size/fps, seconds, triangle-frame
  cost) without rendering. `analyze_project` audits saved
  `architecture.json` (triangle drift is a problem). Surfaced via
  `studio.architecture_scene()` / `architecture_render_plan()` /
  `architecture_analysis()`, CLI `scene-plan` / `architecture-analyze`, and
  `POST /api/architecture/plan`, `GET /api/projects/<id>/architecture`.
- **Phase 13 Provider Registry (2026-12-12, same branch)**:
  `zero/providers/registry.py` adds a read-only catalogue/routing view over
  `ZeroModelManager` — every registered provider's description, per-capability
  available/selected/offering, configured defaults, a summary
  (total/available/offline-only), and honest capability gaps (an
  offline-only structured route counts as a gap: template planning, never
  fabricated text). Routing mirrors `select()` exactly. Surfaced via
  `studio.provider_registry()` / `provider_routing()`, CLI
  `provider-registry`, and `GET /api/providers/registry[/<capability>]`.
- **Phase 14 Command Center integration (2026-12-12, same branch)**:
  `zero/command_center.py` joins the operator surfaces into one read-only
  snapshot — doctor readiness + required failures, database health,
  projects, recent workflows with normalized status counts, the approvals
  inbox, Phase 13 provider summary/gaps, studio availability, and recent
  events — plus derived `attention` items (pending approvals, failed
  checks/workflows, DB health, provider gaps). Surfaced via
  `studio.command_center()`, CLI `command-center`, `GET /api/command-center`,
  and a dashboard Command Center card. Approvals still happen only through
  the existing task endpoints.
- **Phase 15 Performance optimization (2026-12-12, same branch)**: the flat
  renderer path in `zero/render3d.py` gained a vectorised shading/projection
  pre-pass and a flat-colour raster shortcut — character/gallery renders are
  ~40–60% faster locally with byte-identical output (hash-pinned in tests;
  smooth/supersampled path untouched). `zero/performance.py` adds timed
  budgets for the operator surfaces plus a renderer micro-benchmark.
  Surfaced via `studio.performance_report()`, CLI `perf`, and
  `GET /api/performance`.
- **Phase 16 End-to-end testing & release (2026-12-12, same branch)**:
  `zero/release_check.py` turns release readiness into data — version
  single-source vs `pyproject.toml`, CycloneDX SBOM validity/version,
  exactly-13 studios/agents, doctor + database health, critical CLI
  commands, critical web routes, the CI workflow definition (dirty tree
  and missing license notes are warnings; Phase 15 performance budgets
  optional). Surfaced via `studio.release_check()`, CLI `release-check`,
  and `GET /api/release-check`. Phases 2–16 are now complete; the full
  suite plus the local CI gate (`tools/run_ci.py`) are the release gate.
- **Post-release hardening (2026-12-12, same branch)**: dashboard CSS/JS
  externalized to `/dashboard.css` + `/dashboard.js`, all inline handlers
  replaced with delegated `data-action` dispatch, JS-generated inline
  styles replaced with classes, and the API token moved to an escaped
  `<meta>` attribute — so the CSP dropped `'unsafe-inline'` entirely
  (plus `base-uri`, `form-action`, `frame-ancestors`). The two asset
  routes joined the release-check critical routes. Verified in a live
  browser: all cards populate, SSE connects, zero console errors, zero
  inline handlers/styles in the DOM.
- **Video quality upgrade (2026-12-13, same branch)**: deliverable encodes
  upgraded end to end — first encode CRF 20 → 18 (`ShortSpec`, preset stays
  `medium`; at fixed CRF `slow` mostly shrinks files at several times the
  cost), character overlay CRF 20 → 16 near-transparent pass with audio
  stream-copy (no second AAC generation loss) and `+faststart`, scene
  encodes (`zero/scene3d.py`) aligned to CRF 18 with poster extraction,
  spec validation (CRF/preset/fps/dimensions), and a `<stem>.poster.png`
  frame extracted from every short, composite, and scene export
  (`zero/core/media.py: extract_poster`/`poster_timestamp`). The exported-
  pixel character validator still PASSes on upgraded composites and FAILs
  on the bare source.

- **cpp-3d-styles port (Phase 18)**: following the Code to Video (C++)
  skill workflow (find a look → study the recipe → adapt the technique →
  preview/review), recipe 503 "Wet streets at night" and
  `examples/wet-enamel` are ported natively into `zero/render3d.py` as
  opt-in character presets `wet_night` / `wet_enamel` (tight specular
  power 48/64, turquoise/brass rim tints, stable per-part wear hash) plus
  a `wet_night` palette in `zero/theming.py`. Defaults (`draft`/`final`,
  flat-renderer and final-pose hashes) are byte-identical, and the
  presence validator still PASSes on styled exports / FAILs on source.
  `zero/render_backends.py` honestly reports native/C++/Vork readiness
  (this machine: native only — no C++ compiler, no `vork` binary, Intel
  Iris Xe is not a supported Vork Windows target); surfaced via
  `studio.py render-backends` / `video-styles`, `GET
  /api/render-backends` / `/api/video-styles`, and the release check.
  Follow-up fix: `kind="character"` plans now pass `character_quality`
  through (previously dropped, silently rendering `final`); verified
  live with real `wet_night`/`wet_enamel` character workflows
  (projects `prj_80776c6321` / `prj_9894fb403e`) whose sprites match
  regenerated poses pixel-for-pixel and whose composites PASS the
  presence validator (worst-match 0.908 / 0.912).
  Two more follow-up fixes surfaced by a live wet-night scripted short
  (project `prj_ad9d78c5d6`, workflow `wfl_1b5b7c4507`, Completed:
  presence PASS avg 0.9052, quality PASS 100/100, draft-only publish):
  script validation now allows the canonical two `rehook` sections, and
  CLI `approve`/`resume` wait for the restarted runner to settle
  (previously the daemon thread died when the CLI closed the DB,
  stranding the workflow in RUNNING/Pending).
- **Phase 19**: Production Timeline dashboard panel over the Phase 7
  shared-timeline API — project (and optional workflow) selectors,
  read-only edit-track bars + validation problems + production stages
  with live states and approval gates, and a Save-snapshot action
  persisting `production_timeline.json`. Wired via the hardened
  `data-action` dispatch with escaped rendering; the shared-timeline
  route joined the release-check critical routes. First GitHub Actions
  runs also landed in this period: packaging `dynamic = ["version"]`
  fix plus two environment-honest tests took CI from fail → fail → green
  on the stabilization branch, reproduced green on re-run, and green on
  `main` after fast-forwarding it to `cc21e74`.
- **Phase 20**: Piper neural TTS provider (`piper_tts`) added in code only
  — no downloads. It reports available only with a locally installed
  piper binary (`ZERO_PIPER_BIN` or PATH) *and* an existing `.onnx` voice
  (`ZERO_PIPER_VOICE`); synthesis pipes text to piper's stdin and converts
  non-WAV targets via FFmpeg. Registered after Windows SAPI, so SAPI
  stays the default TTS route; select Piper with
  `provider.tts = piper_tts`. `ZERO_PIPER_BIN`/`ZERO_PIPER_VOICE`
  documented in `.env.example` (drift-tested). Ollama likewise remains
  detection-only until explicitly approved/installed.
- **Phase 21**: structured ``script`` option for ``kind="education"`` —
  education plans keep their lesson task (supplied points/sources/scene
  timing) and gain a script task; the video agent composes both
  (scripted narration wins voiceover, captions and duration; education
  remains the fallback and still supplies sources/structure), with
  section cards and the publish approval gate unchanged.
  ``narration_text``/``narration_audio`` remain short-only. Verified
  end-to-end: a scripted lesson completes with presence PASS + quality
  PASS. Same-session probes: Ollama still down on 127.0.0.1:11434;
  faster-whisper ``base`` is not cached on this machine (only
  ``tiny.en`` is), so the STT accuracy upgrade remains an explicit
  download decision.
- **Phase 22**: Release Check + Performance dashboard cards over the
  existing Phase 15/16 read-only endpoints — auto-loaded beside the
  Command Center (performance at ``repeats=1``), escaped rendering,
  refresh buttons. No new API surface: both routes were already
  release-gate critical; the cards make the go/no-go verdict and budget
  margins visible where the operator already works.
- **Phase 23**: Character Intelligence dashboard panel over the Phase 8
  API — auto-populated project select, optional comma-separated pose
  roles, palette chips, placement fit/caption-safety, motion classes,
  pose plan, suggestions and problems with escaped rendering. The
  route joined the release-check critical routes (same treatment as
  the Phase 19 timeline route).
- **Live provider installs (2026-12-14)**: with explicit go-ahead, the
  three previously gated items completed on the development machine
  (no repo code changes; ZERO itself still downloads nothing): the
  Ollama app is running and ZERO's local (git-ignored) config pins
  ``qwen2.5-coder:3b`` — provider available, live generation verified
  through ``OllamaProvider``; Piper 2023.11.14-2 +
  ``en_US-lessac-medium`` voice installed under ``TOOLS\piper\`` with
  ``ZERO_PIPER_BIN``/``ZERO_PIPER_VOICE`` persisted — ``piper_tts``
  available, Windows SAPI still the default TTS route; faster-whisper
  ``base`` downloaded once via ``ZERO_STT_ALLOW_DOWNLOAD=1`` and
  round-trip verified (Piper WAV → ``base`` transcript), ``tiny.en``
  remains the default model. Two tests that assumed no ambient Ollama
  (offline acceptance, Phase 13 catalog) now dead-end the provider
  locally so the suite is green with or without a running server.
  Full suite: 464 passing at the time.
- **Scratch production + provider-routing fixes (2026-12-14)**: a new
  from-scratch project rendered a full 7-scene scripted short
  (1080x1920, final-quality character, presence PASS + quality PASS)
  narrated by Piper (``provider.tts = piper_tts`` in the local
  config); whisper-``base`` transcription of the export confirms the
  narration landed. Testing exposed a real bug: ``--use-model``
  plan-level model planning never engaged because ``_model_plan``
  selected the "structured" capability, which resolves to the
  offline template provider by design; it now falls through to text
  routing when structured resolves offline (live Ollama graph
  verified via ``plan --use-model``; garbage model output still
  falls back deterministically). Regression tests: model-graph
  engagement + garbage/no-model fallbacks (Phase 5 file) and
  story-narrate routing to configured Piper (voice file). Full
  suite: 468 passing at the time.
- **Model-graph validation hardening (2026-12-14)**: model-authored
  plans are no longer trusted on structure alone. ``_model_plan`` now
  canonicalises descriptive task keys onto agent names (unique-agent
  graphs only, topology-preserving), forces publish tasks to require
  approval, and rejects any graph with duplicate keys, dangling or
  cyclic dependencies, a publish task without a preceding quality
  task, or inter-agent contract violations — falling back to the
  deterministic plan instead of failing at workflow creation. The
  prompt now states the required wiring explicitly, and
  ``meta.planner`` truthfully reports ``model`` vs ``deterministic``.
  Live probes: the pinned ``qwen2.5-coder:3b`` graphs are rejected
  and safely fall back (3/3); ``qwen2.5-coder:7b`` authored a
  contract-valid graph (accepted 1/2). Regression tests cover
  canonicalisation + publish gating and five invalid-graph shapes
  (cycle, dangling dep, duplicate keys, publish without quality,
  duplicate agents with descriptive keys). Full suite: 470 passing
  at the time.
- **Doctor visibility (2026-12-14)**: ``doctor`` now reports a
  ``storage`` block (data-dir bytes/files, total project bytes, and
  the five largest projects by size) so render/pose-sheet accumulation
  is visible before it becomes a disk problem. Capability checks also
  flag a configured-but-unavailable provider route instead of silently
  presenting the fallback as the configuration (e.g. "tts via
  windows_sapi (configured piper_tts unavailable; using fallback)" —
  reproduced live in a shell missing the ``ZERO_PIPER_*`` env vars).
  Doctor median cost rose ~72ms → ~390ms on this machine (storage
  walk), still far inside its 10s perf budget. Regression tests in
  the Phase 3 file. Full suite: 472 passing.
- **Pro GUI redesign (2026-12-14)**: the web dashboard got a
  professional design system — tokenised CSS variables, ambient
  gradient background, sticky blurred header with brand mark, hero
  strip, icon card heads with live count badges (projects/workflows/
  approvals), semantic status pills, gradient progress bars, and
  structured Providers/Doctor panels (availability pills, configured
  routes, storage summary with human-readable sizes) instead of raw
  JSON. CSP/no-unsafe-inline posture and all ``data-action``
  delegation preserved; every test-pinned id/string/class hook kept.
  Regression test ``test_pro_design_system_hooks`` in the Phase 17
  file. Full suite: 473 passing. Verified live on the running
  dashboard (GET / 200 with new markup).
- **Friendly GUI pass (2026-12-14)**: header light/dark theme toggle
  (``data-theme="light"`` overrides, persisted in ``localStorage``,
  OS ``prefers-color-scheme`` default), hero quick-nav chips to the
  seven main cards (section ids + ``scroll-margin-top``), warm
  dashed empty-state panels replacing bare "none" text, a
  time-of-day greeting, helper hints under the main form fields, and
  a 15px base font. Delegated ``data-action`` handling and the
  no-unsafe-inline CSP are unchanged. Regression test
  ``test_friendly_gui_hooks`` in the Phase 17 file. Full suite: 474
  passing. Verified live on the running dashboard.

## Tests

- **474 passed, 0 failed** (`unittest discover`): 90 legacy + 384 new.
- Highlights: approval-gate restart, cycle rejection, retry-then-succeed,
  cancel during work, recovery requeue (no replay of completed work),
  provider offline refusal, overlay→validator PASS/FAIL pair, full short
  pipeline e2e, acceptance tests A–G in `tests/test_zero_acceptance.py`
  (education with user facts only, standalone music provenance, architecture
  orbit + gate, multi-agent crash recovery, full offline pipeline), the
  approvals-inbox surfaces, voice round-trip tests in
  `tests/test_zero_voice.py` (real SAPI synth + faster-whisper transcribe;
  honest skips when a provider is absent), and voiceover tests in
  `tests/test_zero_voiceover.py` (plan shape/rejection, renderer pads/trims
  and mixes the narration track, full narrated-short E2E with character
  presence PASS and quality PASS), and tutorial tests in
  `tests/test_zero_tutorial.py` (narration script, CLI wiring, background
  never trips the bar detector, generated-vs-orphan asset partition), and
  scripted-video tests in `tests/test_zero_scripted.py` (script validation/
  assembly, plan wiring, card + background generation, timed renderer
  overlays visible in export frames, fake-provider scripted narration,
  3D quality presets, full scripted E2E with background + cards +
  presence/quality PASS), and Phase 2.0.1 tests in
  `tests/test_zero_phase2.py` (packaging/SBOM/version sync, CLI allowlist
  rejection, token/origin/rate-limit/header/traversal/REST-validation
  boundaries, dashboard escaping), and Phase 3 tests in
  `tests/test_zero_phase3.py` (schema/integrity reporting, read-only file
  verification, legacy-DB migration with pre-backup and data intact,
  interrupted-transaction rollback, verified backup/restore round-trip,
  corrupt-backup rejection, doctor + CLI + web database surfaces), and
  Phase 4 tests in `tests/test_zero_phase4.py` (local CI gate green/red/
  compile-broken behavior, CLI exit codes + report file, workflow triggers/
  runner/install/packaging-smoke steps pinned), and Phase 5 tests in
  `tests/test_zero_phase5.py` (contract registry covers exactly the 13
  specialists, synthetic wiring/any-of/params-escape/producer-mismatch
  cases, all planner kinds validate clean, create-time rejection, handoff
  keys-not-values, engine/studio/CLI/web trace surfaces), and Phase 6 tests
  in `tests/test_zero_phase6.py` (brief phase/studio/output/approval shape,
  readiness checks, script summary, custom-plan contract blockers,
  `production.json` save round-trip, CLI exit codes, web validation), and
  Phase 7 tests in `tests/test_zero_phase7.py` (empty/request/saved-brief
  snapshot composition, workflow-state overlay, project-mismatch rejection,
  allowlist, save round-trip, CLI/web surfaces), and Phase 8 tests in
  `tests/test_zero_phase8.py` (preset detection draft/final/custom, default
  and project-defined spec analysis, motion classes, pose plans, placement
  problems on small frames, CLI/web surfaces), and Phase 9 tests in
  `tests/test_zero_phase9.py` (spec defaults, missing-footage blockers,
  scripted timings/estimates, character severity toggle, duration
  validation, CLI exit code, web validation), and Phase 10 tests in
  `tests/test_zero_phase10.py` (keyword style mapping, duration/loop math,
  validation, generated-bed measurement + provenance, unverified WAV,
  project report, web data-dir restriction, CLI surfaces), and Phase 11
  tests in `tests/test_zero_phase11.py` (preview shape parity with
  Education Studio, placeholder/fact/source/quiz coverage rules, saved
  lesson analysis, no-write preview, CLI/web validation), and Phase 12
  tests in `tests/test_zero_phase12.py` (gallery describe, malformed
  objects/dimensions incl. fallback masking, render-plan math/cost
  warnings, saved-build audit, CLI/web surfaces), and Phase 13 tests in
  `tests/test_zero_phase13.py` (stub-manager catalog/gaps/routing,
  offline-only gap rule, real-catalog shape, CLI/web surfaces), and Phase 14
  tests in `tests/test_zero_phase14.py` (snapshot shape, project filter,
  attention derivation, status normalization, dashboard card, CLI/web), and
  Phase 15 tests in `tests/test_zero_phase15.py` (fake-clock budget logic,
  pixel-identical renderer hash pin, report shape, CLI/web surfaces), and
  Phase 16 tests in `tests/test_zero_phase16.py` (release gate green on the
  repo, honest failures on a fake root, CLI/web surfaces), and hardening
  tests in `tests/test_zero_phase17.py` (CSP without inline allowances,
  external dashboard assets, token meta escaping) — the dashboard was also
  browser-verified live (cards populate, SSE connects, zero console errors) —
  and video-upgrade tests in `tests/test_zero_video_upgrade.py` (deliverable
  defaults, spec validation, poster extraction/PNG check, audio-copy overlay
  with faststart `moov` ordering and presence PASS, scene-encode defaults).

## Known bugs / limitations

- None open in the test suite. Known product limitations (documented in
  `AGENTS.md`): CPU rasteriser speed/quality ceiling; voice is Windows-only
  SAPI system voices (no cloning) and cached-model faster-whisper (tiny.en by
  default — other languages need their model cached or an explicit
  `ZERO_STT_ALLOW_DOWNLOAD=1`); a narration longer than the source clip is
  truncated to the source duration (surfaced as a VideoAgent warning — use
  footage at least as long as the narration); CC upscaling softness;
  synthetic sample assets are test tones/footage only. Disk headroom was
  restored by the 2026-12-14 cleanup (20.99 GB free at the latest doctor
  check; the data dir itself is ~230 MB — ``doctor`` now reports per-project
  storage so accumulation stays visible).
- Two bugs were found *by* the new tests and fixed (approve() not restarting
  the runner; approval ordering tie on 1-second timestamps).

## Dependencies

Runtime: Python 3.12 venv (numpy, Pillow, PyYAML, Flask), FFmpeg/FFprobe 8.0.
Optional: a local Ollama/llama.cpp/OpenAI-compatible model (env-configured).
Development: none beyond unittest (stdlib). No pip installs performed.

## Commands

```powershell
& "..\YoungKushVideoStudio\.venv\Scripts\python.exe" studio.py doctor
& "..\YoungKushVideoStudio\.venv\Scripts\python.exe" studio.py web
& "..\YoungKushVideoStudio\.venv\Scripts\python.exe" -m unittest discover -s tests -t .
```

## Next task

Phases 2–23 are complete on `zero-2.0.1-stabilization` (mirrored to
`main`; GitHub Actions green on both branches). Remaining optional
follow-ups (none required for the 2.0.1 release):

1. Phase B neural TTS (Piper) live install — done 2026-12-14 (see
   above). `piper_tts` is available under the persisted
   `ZERO_PIPER_*` env vars; making it the default TTS route
   (`provider.tts = piper_tts`) remains an operator choice — Windows
   SAPI is still the default.
2. Configure a local model (Ollama) — done 2026-12-14: app running,
   `qwen2.5-coder:3b` pinned in the local config; model-assisted
   planning is available through the existing `--use-model` paths.
3. `ZERO_STT_MODEL=base` cache — done 2026-12-14: model downloaded
   once and verified; `tiny.en` remains the default for speed unless
   `ZERO_STT_MODEL=base` is set.
