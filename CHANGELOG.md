# Changelog

## 2.0.1 — Friendly GUI pass: theme toggle, quick nav, warm empty states (2026-12-14)

Same branch (`zero-2.0.1-stabilization`); ``main`` fast-forwarded to
match after CI goes green there too.

- **Light/dark theme toggle** (header): ``data-theme="light"``
  variable overrides for every surface, persisted in
  ``localStorage`` (``zero-theme``), defaulting to the OS
  ``prefers-color-scheme`` when unset. No inline styles/handlers —
  the toggle is a delegated ``data-action`` like everything else.
- **Quick-nav chips** in the hero jump to Projects, New workflow,
  Approvals, Workflows, Voice, Timeline and Character (new section
  ids + ``scroll-margin-top`` so the sticky header never covers a
  card title).
- **Friendly empty states**: Projects/Workflows/Approvals/Providers/
  Doctor/Studios now explain themselves ("No projects yet — name
  your first one below…", "All clear — no tasks waiting…") inside a
  dashed ``.empty`` panel instead of a bare "none".
- **Greeting + hints**: time-of-day greeting in the hero eyebrow,
  helper ``.hint`` text under the project-name and workflow-request
  fields, and a slightly roomier 15px base font.
- **Tests**: ``test_friendly_gui_hooks`` in
  ``tests/test_zero_phase17.py``. Full suite: 474.

## 2.0.1 — Professional dashboard GUI redesign (2026-12-14)

Same branch (`zero-2.0.1-stabilization`); ``main`` fast-forwarded to
match after CI goes green there too.

- **Design system** (``zero/web/app.py`` ``DASHBOARD_CSS``): tokenised
  CSS custom properties (surfaces, borders, text, semantic ok/warn/bad
  colours, radius/shadow/focus rings), ambient gradient background,
  sticky blurred header with gradient brand mark, hero strip, icon
  card heads with count badges, gradient progress bars, pill status
  chips with semantic colours, hover/focus states, custom scrollbars,
  responsive single-column layout under 680px, and
  ``prefers-reduced-motion`` support. Every JS-dependent class
  (``.card``, ``.row``, ``.pill``, ``.bar>div``, ``.task`` …) and
  test-pinned hook is preserved.
- **Structured panels**: Providers and Doctor now render as rows with
  availability/ok pills (plus configured routes and a storage summary
  with human-readable sizes via ``fmtBytes``) instead of raw JSON
  dumps. Projects/Workflows/Approvals cards show live count badges.
- **Security posture unchanged**: CSS/JS stay external
  (``/dashboard.css``, ``/dashboard.js``), handlers stay delegated
  via ``data-action``, CSP still has no ``'unsafe-inline'``.
- **Tests**: ``test_pro_design_system_hooks`` in
  ``tests/test_zero_phase17.py`` pins the design-system markers,
  badge ids and structured-rendering JS. Full suite: 473.

## 2.0.1 — Doctor storage report + configured-route honesty (2026-12-14)

Same branch (`zero-2.0.1-stabilization`); ``main`` fast-forwarded to
match after CI goes green there too.

- **Storage block** (``zero/app.py`` ``doctor()``): reports data-dir
  bytes/files, total project bytes, and the five largest projects —
  renders and pose sheets accumulate silently, so growth is now
  visible in the standard diagnostic. Live on this machine: data dir
  230,460,860 bytes / 448 files, projects 218,233,089 bytes, largest
  projects listed by name.
- **Configured-route honesty**: capability checks append
  "(configured X unavailable; using fallback)" when the
  ``provider.<capability>`` pin names a provider that is not
  currently available, instead of presenting the fallback provider as
  if it were the configuration. Verified live: with ``piper_tts``
  pinned but ``ZERO_PIPER_*`` absent from the shell, doctor reports
  "tts via windows_sapi (configured piper_tts unavailable; using
  fallback)".
- **Cost**: doctor median ~72 ms → ~390 ms here (storage walk);
  10 s perf budget unaffected (``perf`` still within budgets).
- **Tests**: storage reporting and unavailable-configured-TTS flag in
  ``tests/test_zero_phase3.py``. Full suite: 472.

## 2.0.1 — Model-graph validation hardening (2026-12-14)

Same branch (`zero-2.0.1-stabilization`); ``main`` fast-forwarded to
match after CI goes green there too.

- **Validation gate** (``zero/orchestrator.py``): a model-authored
  graph is now accepted only if it has unique keys, existing
  dependencies, no cycles, a quality task before every publish task,
  and satisfies the Phase 5 inter-agent contracts the workflow
  engine enforces at create time. Anything else discards the model
  plan for the deterministic one at plan time — previously such
  graphs were accepted by the planner and then failed workflow
  creation. ``meta.planner`` now truthfully reports ``model`` when a
  model graph wins.
- **Canonicalisation**: descriptive keys (``opening``, ``clip``…)
  are mapped deterministically onto agent names when each agent
  appears once (dependencies rewritten through the same map), and
  publish tasks are forced to ``requires_approval=True``. The
  ``--use-model`` prompt now states the required wiring
  (animation←video+character, quality←animation,
  publish←animation+quality).
- **Live behaviour**: pinned ``qwen2.5-coder:3b`` graphs are rejected
  and fall back deterministically (safe degradation);
  ``qwen2.5-coder:7b`` authored a contract-valid graph (1/2 probes
  accepted). Default planning remains deterministic and offline.
- **Tests**: canonicalisation + publish gating, planner-meta
  reporting, and five invalid-graph fallbacks (cycle, dangling dep,
  duplicate keys, publish without quality, duplicate agents).
  Full suite: 470.

## 2.0.1 — Scratch full-scene production + model-plan routing fix (2026-12-14)

Same branch (`zero-2.0.1-stabilization`); ``main`` fast-forwarded to
match after CI goes green there too.

- **Scratch production test**: a brand-new project rendered a full
  7-scene scripted short from scratch (1080x1920, final-quality
  character, Piper narration via ``provider.tts = piper_tts`` in the
  local config): workflow Completed, character presence PASS,
  quality PASS, poster beside the export; whisper-``base``
  transcription of the exported audio confirms every scripted line.
- **Bug fix** (``zero/orchestrator.py``): ``_model_plan`` selected
  the "structured" capability, which resolves to the offline
  template provider by design, so ``--use-model`` planning silently
  never engaged. It now falls through to text routing when
  structured resolves offline. Verified live: ``plan --use-model``
  returns a model-authored task graph from the local Ollama model;
  garbage model output still falls back to the deterministic plan.
- **Tests**: model-graph engagement, garbage-output fallback and
  no-model fallback (``tests/test_zero_phase5.py``); story
  ``narrate()`` routing to configured Piper
  (``tests/test_zero_voice.py``). Full suite: 468.

## 2.0.1 — Live provider installs + ambient-Ollama test isolation (2026-12-14)

Same branch (`zero-2.0.1-stabilization`); ``main`` fast-forwarded to
match after CI goes green there too.

- **Machine state (nothing downloaded by ZERO itself)**: the Ollama
  app is running with ``qwen2.5-coder:3b`` pinned in the local
  git-ignored ``zero.config.json`` (live generation verified through
  ``OllamaProvider``); Piper + the ``en_US-lessac-medium`` voice are
  installed live outside the repo (``TOOLS\piper\``) with
  ``ZERO_PIPER_BIN``/``ZERO_PIPER_VOICE`` persisted — ``piper_tts``
  available, Windows SAPI still the default TTS route;
  faster-whisper ``base`` cached via one explicit
  ``ZERO_STT_ALLOW_DOWNLOAD=1`` first use and verified by a
  Piper→Whisper round-trip (``tiny.en`` remains the default STT
  model).
- **Test isolation**: the offline acceptance test and the Phase 13
  catalog test assumed no ambient Ollama server; they now point the
  provider at a dead loopback port so the no-model cases stay pinned
  deterministically on any machine. Full suite: 464 passing.

## 2.0.1 — Character Intelligence dashboard panel (Phase 23, 2026-12-14)

Same branch (`zero-2.0.1-stabilization`); ``main`` fast-forwarded to
match after CI goes green there too.

- **Character panel** (`zero/web/app.py`): full-width dashboard card over
  the existing Phase 8 API — project selector (auto-populated and
  auto-loaded alongside the timeline panel), optional comma-separated
  pose roles, ready/problems verdict, defined-vs-default indicator,
  palette chips (hex text, no inline styles), placement fit and
  caption-safety, motion classes, pose plan, suggestions, and problems.
  Rendering follows the hardened patterns (``data-action`` dispatch,
  ``esc()`` on every value).
- **Release gate**: ``/api/projects/<project_id>/character-intelligence``
  added to the critical routes in ``zero/release_check.py``.
- **Tests**: ``tests/test_zero_phase23.py`` — 6 tests (panel hooks, JS
  wiring + no-inline-handlers, endpoint shape on a fresh project,
  roles-driven pose plan, 404 mapping, critical-route listing).
  Full suite: 464.

## 2.0.1 — Operator dashboard cards: release check + performance (Phase 22, 2026-12-14)

Same branch (`zero-2.0.1-stabilization`); ``main`` fast-forwarded to
match after CI goes green there too.

- **Release Check card** (`zero/web/app.py`): the Phase 16 readiness
  gate now renders on the dashboard — ready/blocked verdict pill, every
  check with its detail and required/optional marker, and required
  failures called out. Refresh re-runs the gate.
- **Performance card**: the Phase 15 timed operations render with
  median-vs-budget margins and ok/failed pills (measured at
  ``repeats=1`` on load to keep the page light). Both cards auto-load
  beside the Command Center and follow the hardened patterns
  (``data-action`` dispatch, ``esc()`` everywhere, no inline handlers).
  No new API surface — both routes were already release-gate critical.
- **Tests**: ``tests/test_zero_phase22.py`` — 6 tests (card hooks, JS
  wiring + no-inline-handlers, release-check shape + performance param,
  performance shape, critical-route listing). Full suite: 458.

## 2.0.1 — Scripted education structure (Phase 21, 2026-12-13)

Same branch (`zero-2.0.1-stabilization`); ``main`` fast-forwarded to
match after CI goes green there too.

- **Structured script for lessons** (`zero/orchestrator.py`): the
  ``script`` option is now accepted for ``kind="education"`` in addition
  to ``kind="short"``. Education plans keep their lesson task (supplied
  ``points``/``sources``/``scene_seconds``) and gain a script task; the
  video task depends on both, so the existing video agent composition
  applies — scripted narration supplies voiceover, heard captions,
  duration and section cards, while education remains the fallback and
  still supplies sources/structure. The thumbnail depends on both, and
  the publish approval gate is unchanged. ``narration_text`` /
  ``narration_audio`` remain short-only, and ``script`` stays rejected
  for music/architecture/character/custom kinds.
- **Tests**: ``tests/test_zero_phase21.py`` — 6 tests (plan shape +
  contract validity, unchanged unscripted education plan, short-only
  narration guards, other-kind rejections, and a skip-aware end-to-end
  scripted lesson asserting presence PASS + quality PASS); the pinned
  rejection test in ``tests/test_zero_scripted.py`` flipped to the new
  education-allowed behaviour. Full suite: 452.
- **Probes (no downloads)**: Ollama still unreachable on
  127.0.0.1:11434; faster-whisper ``base`` is not cached on this machine
  (only ``tiny.en``), correcting the earlier status note — both remain
  explicit-gate install decisions, recorded in ``docs/PROJECT_STATUS.md``.

## 2.0.1 — Piper TTS provider, code only (Phase 20, 2026-12-13)

Same branch (`zero-2.0.1-stabilization`); ``main`` fast-forwarded to
match after CI goes green there too. No downloads: Piper itself and
voice models are never installed by ZERO.

- **Piper provider** (`zero/providers/base.py`): new ``PiperProvider``
  (``piper_tts``, offline TTS capability). Reports available only when a
  piper executable resolves (``ZERO_PIPER_BIN`` or PATH) *and* a voice
  model exists (``ZERO_PIPER_VOICE`` → ``.onnx`` file); every other
  state refuses honestly with the reason, mirroring faster-whisper.
  Synthesis pipes text to piper's stdin, writes WAV, and converts
  non-WAV targets with the existing FFmpeg helper.
- **Routing** (`zero/providers/manager.py`, ``zero/providers/__init__.py``):
  registered after Windows SAPI so the default TTS route is unchanged;
  select Piper explicitly via ``provider.tts = piper_tts``. The registry
  catalogue, doctor, dashboard, and CLI pick it up automatically.
- **Env docs** (``.env.example``): ``ZERO_PIPER_BIN`` /
  ``ZERO_PIPER_VOICE`` documented (the Phase 17 drift test enforces
  coverage of every ``ZERO_*`` read).
- **Tests**: ``TestPiperProviderOptIn`` in ``tests/test_zero_voice.py``
  — 9 tests (missing binary / unconfigured voice / missing voice file
  refusals, readiness, empty-text refusal, faked-subprocess WAV
  synthesis via stdin, honest failure error, FFmpeg conversion branch,
  manager routing). Full suite: 446.

## 2.0.1 — Production Timeline dashboard panel (Phase 19, 2026-12-13)

Same branch (`zero-2.0.1-stabilization`); ``main`` fast-forwarded to
match after CI went green there too.

- **Timeline panel** (`zero/web/app.py`): new full-width dashboard card
  over the existing Phase 7 API — project selector (auto-populated and
  auto-loaded), optional workflow ID, edit-track duration bars,
  validation problems, production stages with live status pills and
  approval-gate markers, and brief blockers. ``Save snapshot`` POSTs to
  the existing route and persists ``production_timeline.json``.
  Rendering follows the hardened dashboard patterns (``data-action``
  dispatch, ``esc()`` on every interpolated value, no inline handlers).
- **Release gate**: ``/api/projects/<project_id>/shared-timeline``
  added to the critical routes in ``zero/release_check.py``.
- **CI trial fixes** (same release window): ``pyproject.toml`` now
  declares ``dynamic = ["version"]``; ``test_config`` resolves expected
  paths (8.3 short names on runners) and the STT-refusal test accepts
  "not installed" when faster-whisper is absent. GitHub Actions went
  fail → fail → **green** on the stabilization branch (twice), then
  green on ``main`` after the fast-forward merge.
- **Tests**: `tests/test_zero_phase19.py` — 7 tests (panel hooks, JS
  wiring + no-inline-handlers, stage building, empty-brief validity,
  snapshot persistence, 404 mapping, critical-route listing).
  Full suite: 437.

## 2.0.1 — cpp-3d-styles port + render backends (2026-12-13)

Same branch (`zero-2.0.1-stabilization`). External sources studied:
petergpt/cpp-3d-styles (Code to Video (C++) skill) and voyager-so/vork.

- **Native style presets**: `wet_night` (recipe 503) and `wet_enamel`
  (examples/wet-enamel) added to `zero/character.py` `QUALITY_PRESETS`,
  selectable via the existing `character_quality` option. Renderer gains
  opt-in `specular_power`, `rim_color`, and per-part `wear` (stable
  triangle-index hash) in `zero/render3d.py`; all default to the original
  look, so `draft`/`final` renders are byte-identical (hash-pinned).
- **`wet_night` palette** in `zero/theming.py` (gold accent, turquoise
  glow, night-blue gradient whose top edge stays clear of the letterbox
  detector).
- **Honest backend detection** (`zero/render_backends.py`): reports
  native/C++ (cl/g++/clang++/cmake on PATH) and Vork (binary + supported
  GPU) readiness plus GPU names, without installing anything. On this
  machine only the native renderer is available, which is also the
  recommended backend. Surfaces: `render-backends` / `video-styles` CLI,
  `GET /api/render-backends` / `/api/video-styles`, release-check critical
  CLI/routes.
- **Follow-up fix**: ``kind="character"`` orchestrator plans now pass
  ``character_quality`` through to the character task (previously
  dropped, so character-kind runs silently used ``final``). Verified
  live: real ``wet_night`` / ``wet_enamel`` character workflows whose
  on-disk sprites match regenerated poses pixel-for-pixel, and whose
  exported composites PASS the presence validator.
- **Follow-up fixes** (from a live wet-night scripted short run):
  script validation allows the canonical two ``rehook`` sections
  (``zero/scripting.py``), and CLI ``approve``/``resume`` now wait for
  the restarted runner thread to settle instead of exiting and closing
  the DB under it (``zero/cli.py``, ``--timeout`` option, clean pause on
  timeout). The live run (``prj_ad9d78c5d6``) completed end-to-end:
  presence PASS (avg 0.9052), quality PASS 100/100, publish draft only.
- **CI trial fix**: first GitHub Actions run failed in 5s at
  ``pip install .`` — ``pyproject.toml`` declared the setuptools dynamic
  version but not ``project.dynamic = ["version"]`` (PEP 621), so the
  build was rejected. Fixed and regression-tested; wheel builds to
  ``zero_young_master_studio-2.0.1`` and the installed ``zero-studio``
  console script passes ``version``/``doctor`` in a clean venv. The
  next CI run exposed two environment-coupled tests, both fixed:
  ``test_local_file_allowed_when_not_checking_files`` compared
  unresolved paths (``RUNNER~1`` 8.3 short names on runners vs the
  resolved ``runneradmin`` form), and
  ``test_uncached_stt_model_reports_unavailable`` assumed
  faster-whisper was installed (CI reports "not installed" instead of
  "not cached").
- **Tests**: `tests/test_zero_phase18.py` — 16 tests (preset registration
  and default-pinning, deterministic/distinct styled renders, styled
  presence validator PASS on export / FAIL on source, palette bars
  check, backend honesty vs PATH, CLI/web/studio surfaces, character-kind
  quality wiring, CLI approval-gate completion) plus one two-rehook
  normalization test in `tests/test_zero_scripted.py`. Full suite: 430.

## 2.0.1 — Video quality upgrade (2026-12-13)

Same branch (`zero-2.0.1-stabilization`).

- **Higher-quality deliverable encodes**: first encode CRF 20 → 18
  (``zero/render_video.py``, preset stays ``medium`` — at fixed CRF,
  ``slow`` mainly shrinks files at several times the encode cost), and the
  character overlay (``zero/compositor.py``) is now a near-transparent
  CRF 16 pass with audio stream-copy (``audio_bitrate="copy"`` default; no
  second AAC generation) and ``+faststart``. Scene encodes
  (``zero/scene3d.py``) aligned to CRF 18.
- **Poster frames on every export**: ``zero/core/media.py`` gains
  ``extract_poster()`` / ``poster_timestamp()``; ``render_short``,
  ``overlay_character``, and scene ``encode_frames`` each write a
  ``<stem>.poster.png`` beside the video (best-effort) and report it.
- **Spec validation**: ``ShortSpec`` and scene encodes reject out-of-range
  CRF/fps, unknown presets, and odd/degenerate dimensions before FFmpeg.
- **Tests**: ``tests/test_zero_video_upgrade.py`` — 6 tests (defaults,
  validation, poster PNG, audio-copy + faststart + presence PASS on the
  upgraded composite, scene encode). Phase 9 spec expectation updated to
  CRF 18. Character validator still PASSes on composites and FAILs on
  bare source. Full suite: 413.

## 2.0.1 — Post-release hardening: dashboard CSP (2026-12-12)

Same branch (`zero-2.0.1-stabilization`).

- **External dashboard assets** (``zero/web/app.py``): CSS/JS moved to
  ``/dashboard.css`` + ``/dashboard.js``; inline handlers replaced with
  delegated ``data-action`` dispatch; JS-generated inline styles replaced
  with classes (progress-bar width set via CSSOM); API token now travels
  in an html-escaped ``<meta>`` attribute read by the script.
- **CSP without inline allowances**: ``script-src 'self'; style-src 'self'``
  plus ``base-uri 'self'``, ``form-action 'self'``,
  ``frame-ancestors 'none'``. Asset routes added to the release-check
  critical routes.
- **Tests**: ``tests/test_zero_phase17.py`` — 5 tests (CSP absent on all
  surfaces, asset mimetypes, no inline handlers/styles in HTML or JS,
  token meta escaping round-trip). Phase 2/14/voice dashboard assertions
  updated to the external-asset layout. Full suite: 406. Dashboard also
  verified live in a browser (zero console errors). Same-day follow-up:
  ``.env.example`` rewritten to match the env vars the code actually reads
  (dead ``ZERO_OLLAMA_*``/``ZERO_LLAMA_URL`` names removed; data-dir, voice
  and web-security vars documented) with a scan-based drift test. Suite: 407.

## 2.0.1 — Phase 16: End-to-end testing & release (2026-12-12)

Same branch (`zero-2.0.1-stabilization`). Phases 2–16 complete.

- **Release check** (``zero/release_check.py``): version single-source vs
  ``pyproject.toml``, CycloneDX SBOM validity/version/components, exactly-13
  studios/agents, doctor + database health, critical CLI commands and web
  routes, CI workflow definition; dirty tree / license notes are warnings,
  Phase 15 performance budgets optional. ``ready_to_release`` verdict.
- **Surfaces**: ``studio.release_check()``, CLI ``release-check
  [--performance]`` (exit 1 when a required gate fails),
  ``GET /api/release-check``.
- **Tests**: ``tests/test_zero_phase16.py`` — 5 tests. Full suite: 401.

## 2.0.1 — Phase 15: Performance optimization (2026-12-12)

Same branch (`zero-2.0.1-stabilization`). Renderer output is byte-identical;
the smooth/supersampled path is untouched.

- **Renderer fast path** (``zero/render3d.py``): vectorised flat-shading
  pre-pass (normals, back-face culling, camera projection, per-face shade
  batched over all triangles) and a flat-colour raster shortcut that skips
  full-region barycentric blends when all vertex colours match. Locally
  ~40–60% faster on character/gallery renders; pixel hashes unchanged.
- **Performance budgets** (``zero/performance.py``): medians/mins for
  database_status, provider_status, studio_status, doctor, project/workflow
  lists and a 120x120 box render, each against an explicit ms budget with a
  ``within_budgets`` verdict (injectable clock for deterministic tests).
- **Surfaces**: ``studio.performance_report()``, CLI ``perf [--repeats N]``
  (exit 1 when a budget is blown), ``GET /api/performance``.
- **Tests**: ``tests/test_zero_phase15.py`` — 8 tests. Full suite: 396.

## 2.0.1 — Phase 14: Command Center integration (2026-12-12)

Same branch (`zero-2.0.1-stabilization`). Read-only aggregation; approvals
still go through the existing task endpoints.

- **Command Center snapshot** (``zero/command_center.py``): doctor readiness
  and required failures, database health, project summaries, recent
  workflows with normalized status counts, approvals inbox, Phase 13
  provider summary/gaps, studio availability, recent events, and derived
  ``attention`` items for anything needing a human.
- **Surfaces**: ``studio.command_center()``, CLI ``command-center
  [--limit N] [--project ID]``, ``GET /api/command-center``, and a dashboard
  Command Center card (ready/degraded pill, counts, attention list).
- **Tests**: ``tests/test_zero_phase14.py`` — 6 tests. Full suite: 388.

## 2.0.1 — Phase 13: Provider Registry (2026-12-12)

Same branch (`zero-2.0.1-stabilization`). Read-only; registration and
configuration are unchanged.

- **Provider registry** (``zero/providers/registry.py``): catalogue of every
  registered provider (description, availability), per-capability
  available/selected/offering routing mirroring ``select()``, configured
  defaults, summary counts, and honest capability gaps — an offline-only
  structured route is a gap (deterministic template planning, never
  fabricated text); missing TTS/STT/image/video providers are reported with
  what ZERO does instead.
- **Surfaces**: ``studio.provider_registry()`` / ``provider_routing()``,
  CLI ``provider-registry [--capability X]``,
  ``GET /api/providers/registry[/<capability>]``.
- **Tests**: ``tests/test_zero_phase13.py`` — 7 tests. Full suite: 382.

## 2.0.1 — Phase 12: 3D & Architecture Studio (2026-12-12)

Same branch (`zero-2.0.1-stabilization`). Read-only planning; rendering
still happens only through Architecture Studio.

- **Scene planner** (``zero/scene_planner.py``): validates scene specs
  (object 3-vectors, positive sizes, requested dimensions — checked before
  the empty-scene gallery fallback can mask them), palette/emissive
  inventory, built-mesh triangle count, default orbit camera.
- **Render plans**: frames/size/fps validation with duration and
  triangle-frame cost estimates (high-cost warning), preview/video names.
- **Project audit**: saved ``architecture.json`` re-described; triangle
  drift between file and description is a problem.
- **Surfaces**: ``studio.architecture_scene()`` /
  ``architecture_render_plan()`` / ``architecture_analysis()``, CLI
  ``scene-plan`` / ``architecture-analyze``, ``POST /api/architecture/plan``,
  ``GET /api/projects/<id>/architecture``.
- **Tests**: ``tests/test_zero_phase12.py`` — 13 tests. Full suite: 375.

## 2.0.1 — Phase 11: Learning Intelligence (2026-12-12)

Same branch (`zero-2.0.1-stabilization`). Structure-only analysis; ZERO's
no-fabricated-facts rule is unchanged.

- **Learning intelligence** (``zero/learning.py``): in-memory lesson preview
  mirroring ``EducationStudio.lesson`` scene-for-scene (writes nothing), and
  coverage analysis — fact vs placeholder scenes, sources, quiz presence,
  caption coverage, scene pacing, duplicate narration — as
  problems/warnings with a ``ready`` verdict and coverage metrics.
- **Surfaces**: ``studio.learning_preview()`` / ``learning_analysis()``,
  CLI ``learning-preview`` / ``learning-analyze`` (exit 1 when not ready),
  ``POST /api/learning/preview``, ``GET /api/projects/<id>/learning``.
- **Tests**: ``tests/test_zero_phase11.py`` — 11 tests. Full suite: 362.

## 2.0.1 — Phase 10: Music Studio (2026-12-12)

Same branch (`zero-2.0.1-stabilization`). Planning/analysis only; synthesis
still happens exclusively through Music Studio ``create()``.

- **Music planner** (``zero/music_planner.py``): deterministic keyword style
  recommendation (cinematic/lofi/driving with style defaults), BPM (40-200)
  and bars (1-64) validation mirroring ``compose()`` clamps, bar/duration
  math and target-loop counts.
- **Track analysis**: WAV channels/rate/duration/peak dBFS measured with
  stdlib ``wave`` + numpy; provenance manifest cross-check (unverified when
  missing — reported, never upgraded).
- **Project report**: audio assets plus generated beds under
  ``assets/music/`` with verified counts and total duration.
- **Surfaces**: ``studio.music_plan()`` / ``music_track()`` /
  ``music_project_report()``, CLI ``music-plan`` / ``music-analyze``,
  ``POST /api/music/plan``, ``GET /api/music/track`` (data-dir restricted),
  ``GET /api/projects/<id>/music/report``.
- **Tests**: ``tests/test_zero_phase10.py`` — 10 tests. Full suite: 351.

## 2.0.1 — Phase 9: Video & Shorts pipeline (2026-12-12)

Same branch (`zero-2.0.1-stabilization`). Read-only preflight; no rendering.

- **Shorts preflight** (`zero/shorts_pipeline.py`): FFmpeg/FFprobe/title-font
  checks; footage presence and duration-vs-narration cover (scripted
  estimates via ``scripting`` timings or an explicit duration); Phase 8
  character readiness (required or warning); Phase 5 contract validation;
  ``ShortSpec`` defaults (1080x1920 @ 30 fps, CRF 20, medium); scripted
  section start/end boundaries; deterministic ``<slug>.mp4`` output naming;
  ``can_render``/``blockers`` verdict.
- **Surfaces**: ``studio.shorts_preflight()``, CLI ``shorts-preflight``
  (exit 1 when blocked), ``POST /api/projects/<id>/shorts/preflight``.
- **Tests**: ``tests/test_zero_phase9.py`` — 8 tests. Full suite: 341.

## 2.0.1 — Phase 8: Young Master character intelligence (2026-12-12)

Same branch (`zero-2.0.1-stabilization`). Read-only analysis; no rendering,
spec mutation, or presence-claim changes (the compositor validator remains
the only proof).

- **Character intelligence** (`zero/character_intelligence.py`): palette and
  colour map, triangle count, quality-preset match (draft/final/custom),
  stride/bob motion classes (static/gentle/standard/energetic etc.),
  default composite region fit and caption-band safety for any target
  frame, camera defaults, deterministic per-role pose plan
  (hook/lock-in/body/rehook/closing/cta), suggestions, `problems`, `ready`.
- **Surfaces**: `studio.character_intelligence()`, CLI
  `character-intelligence` (exit 1 when placement problems exist),
  `GET /api/projects/<id>/character-intelligence`.
- **Tests**: `tests/test_zero_phase8.py` — 13 tests. Full suite: 333.

## 2.0.1 — Phase 7: Shared production timeline (2026-12-12)

Same branch (`zero-2.0.1-stabilization`). Additive read model; the edit
timeline and briefs are never mutated by building a snapshot.

- **Shared timeline** (`zero/production_timeline.py`):
  `SharedProductionTimeline.build()` composes the Timeline Studio edit view
  (tracks, clip counts/durations, markers, validation) with production
  stages from a fresh Phase 6 brief or the saved `production.json`, plus
  live per-step states/attempts/timings from `engine.trace()` when a
  workflow id is given. Cross-project workflow ids are rejected.
- **Persistence**: snapshots save as allowlisted `production_timeline.json`
  (`PROJECT_DOCUMENTS` count 12).
- **Surfaces**: `studio.shared_timeline()` / `save_shared_timeline()`, CLI
  `shared-timeline` (exit 1 when edit validation fails),
  `GET|POST /api/projects/<id>/shared-timeline`.
- **Tests**: `tests/test_zero_phase7.py` — 11 tests. Full suite: 320.

## 2.0.1 — Phase 6: Production Director (2026-12-12)

Same branch (`zero-2.0.1-stabilization`). Additive pre-production layer; no
engine, planner, agent, or studio behaviour changes, and nothing executes
from a brief.

- **Production briefs** (`zero/director.py`): `ProductionDirector.brief()`
  calls the same deterministic planner used by `submit()`, then annotates
  each task as a production phase with agent → studio mapping, direct
  dependencies, human-approval gates, and Phase 5 declared
  `expected_outputs`.
- **Readiness checks**: FFmpeg presence (required for render plans), model
  planner availability (warning-only — deterministic templates remain valid
  offline), TTS availability when narration/script options are present
  (required), project video-asset presence for timeline/video plans
  (warning), and data-drive disk headroom.
- **Script summary**: structured Hook→Lock-in→Body→Rehook→Closing→CTA
  scripts are summarised by role and estimated duration (invalid scripts
  report `valid: false` with the validation error rather than hiding it).
- **Verdict + persistence**: `contract_problems`, `blockers`, and
  `can_produce` make unwired custom plans fail visibly before execution;
  `save_brief()` persists the brief as allowlisted `production.json`
  (`PROJECT_DOCUMENTS` count 11).
- **Surfaces**: `ZeroStudio.production_brief()` /
  `save_production_brief()`, CLI `brief` (exit 1 when `can_produce` is
  false), `POST /api/production/brief` (200 read-only, 201 when saved,
  Phase 2-style JSON validation).
- **Tests**: `tests/test_zero_phase6.py` — 12 tests. Full suite: 309.

## 2.0.1 — Phase 5: Agent orchestration & communication (2026-12-12)

Same branch (`zero-2.0.1-stabilization`). No agent behaviour changes —
this phase makes the existing communication explicit and enforceable.

- **Agent contracts** (`zero/agents/contracts.py`): for all 13 specialists,
  declared `provides` output keys, hard `requires` / `requires_any_of`
  dependency wiring (with `msg.params` escapes, mirroring the agents'
  param-first fallbacks), and `soft_requires` for best-effort `.get` reads.
  Derived from the specialists' actual `msg.dep(...)` calls.
- **Create-time enforcement**: `WorkflowEngine.create()` rejects plans whose
  known agents have unwired hard dependencies or whose producers don't
  declare the hard-read output keys. Unknown agents (test doubles, future
  custom agents) are skipped — contracts are opt-in. Every deterministic
  planner kind (short/education/music/architecture/character, narrated
  shorts) validates clean.
- **Handoff events**: each task completion now emits `agent.handoff` with
  the producer's output KEYS (never values) and the consuming task keys —
  the communication graph is auditable from the event log with no content
  leakage.
- **Trace surfaces**: `engine.trace()` / `studio.orchestration_trace()`,
  CLI `trace <workflow_id>`, `GET /api/workflows/<id>/trace` — declared vs
  observed provides, consumers, soft requires, status, timings.
- **Tests**: `tests/test_zero_phase5.py` — 22 tests. Full suite: 297.
- **Environment**: C: hit 0 bytes free (sibling-project renders under
  `TOOLS/output/`); two acceptance ffmpeg fixtures failed ENOSPC mid-run.
  User approved deleting `TOOLS/output/rea-video-gta6-cheats` (4.1 GB);
  ZERO repo/data untouched. Re-run: 297/297 OK.

## 2.0.1 — Phase 4: Continuous integration (2026-12-12)

Same branch (`zero-2.0.1-stabilization`).

- **Local CI gate** `tools/run_ci.py`: compileall + full `unittest discover`
  with durations/counts and a failure tail, JSON report to `ci-report.json`
  (git-ignored), exit 0 only when compile and every test pass. Test step is
  skipped when compilation fails.
- **GitHub Actions workflow** `.github/workflows/zero-ci.yml`:
  windows-latest, Python 3.12 (pip cache), FFmpeg via Chocolatey,
  `pip install -r requirements.txt`, then a fresh-install packaging smoke
  step (`pip install .` + `zero-studio version`) — proving on a networked
  runner what the offline dev venv (no pip/setuptools) cannot. Compile +
  full suite follow. Voice/STT tests skip honestly without faster-whisper.
  There is no git remote yet, so the workflow activates on first push.
- **Tests**: `tests/test_zero_phase4.py` — 8 tests (gate green/red/
  compile-broken on synthetic suites, CLI exit codes + report file,
  workflow triggers/runner/install/packaging steps pinned). Full suite: 275.

## 2.0.1 — Phase 3: Database integrity & backups (2026-12-12)

Same branch (`zero-2.0.1-stabilization`), verified against the live
`studio_data` DB (integrity ok, schema v1, 3 projects / 6 workflows /
42 tasks / 181 events).

- **Real migration loop** (`zero/core/db.py`): each `MIGRATIONS` entry now
  applies exactly once with its `schema_version` row in the same batch;
  previously migration 1 re-ran `executescript` on every open. Before any
  pending migration runs against a data-bearing database, a verified
  snapshot is taken (`backups/*-pre-migration-*.db`).
- **Durability**: `PRAGMA synchronous=FULL` (was NORMAL) — commits now
  survive power loss, not just process crashes.
- **Integrity reporting**: `Database.integrity_report()` (integrity_check,
  foreign_key_check, schema version vs expected, per-table counts, WAL
  size) and `verify_database_file()` — a read-only (`mode=ro`) offline
  verifier that never migrates or mutates the file it checks.
- **Verified backups**: `ProjectManager.backup_database()` now verifies
  the snapshot after creation; a failed verification deletes the bad file
  and raises instead of reporting success.
- **Verified restore**: `restore_from()` refuses unverified sources before
  touching the live file, snapshots the current DB first
  (`*-pre-restore-*.db`, returned as the safety backup), and rolls back if
  the swap fails. Restore is CLI-only (`restore-db`) by design.
- **Surfaces**: `doctor` database check now runs a real integrity check
  (and embeds the full report); CLI `db-status` / `db-verify` / `restore-db`;
  web `GET /api/database` + `POST /api/database/backup` (201).
- **Test-infra fix**: `test_zero_config_db` leaked `ZERO_DATA_DIR` into the
  shared scratch dir `test_config_override` for every later suite (restore
  only happened when the var was previously set) — later suites silently
  shared one accumulating DB. Leak fixed; Phase 3 studio tests additionally
  scrub data-dir env vars. Scratch residue removed.
- **Tests**: `tests/test_zero_phase3.py` — 15 tests (schema/integrity,
  read-only verify, truncation detection, legacy migration with pre-backup,
  no re-migrate on reopen, interrupted-transaction rollback, backup/restore
  round-trip with safety copy, corrupt/live-source rejection, doctor, CLI,
  web). Full suite: 267 passed.

## 2.0.1 — Phase 2: Branching, Security & Packaging (2026-12-12)

Branch `zero-2.0.1-stabilization`, checkpointed from `main` at `966f648`.
No working modules rewritten; no features removed; SQLite DB and all user
projects untouched.

- **Git protection**: repository initialised in `ZERO/` (previously
  unversioned). `main` holds the 2.0.0 checkpoint; development happens on
  `zero-2.0.1-stabilization`. Runtime data (`studio_data/`), local
  `config.yaml` (secret-free, personal paths), re-downloadable CC clips
  (`assets/cc/`), logs and the regenerable tutorial MP4 are git-ignored —
  files preserved on disk.
- **Packaging**: new `pyproject.toml` — version dynamic from
  `zero.VERSION` (= 2.0.1), setuptools discovery for `zero*` + `processing*`,
  `zero-studio` console script, runtime deps declared (Flask, numpy, Pillow,
  PyYAML, yt-dlp; faster-whisper/opencv optional).
  `requirements.txt` completed with Flask + numpy. CycloneDX `SBOM.json`
  generated from actually-installed versions (`tools/make_sbom.py`).
  `studio.py` carries the executable bit in git.
- **Web bridge security** (`zero/web/app.py`, Flask — this repo has no
  Express/TypeScript layer): loopback bind by default with a hard guard in
  both `main()` and the CLI `web` command (non-loopback needs
  `ZERO_WEB_ALLOW_NONLOCAL=1` **and** `ZERO_API_TOKEN`); token auth for
  `/api/` + `/artifacts/` when configured (health exempt); foreign-`Origin`
  mutating requests rejected (403); per-IP rate limiting (429,
  `ZERO_RATE_LIMIT_PER_MINUTE`, default 600); security headers on every
  response (CSP, nosniff, frame-deny, referrer-policy, no-store on API);
  JSON 404/405/413; sanitized 500s with server-side logging; 1 MiB body cap.
- **REST boundaries**: project kind allowlist + name/description limits,
  workflow kind/options/`use_model` type validation, speak text/rate limits,
  asset-import path-exists + extension allowlist, `since` parse errors as
  400, audio-extension check on transcribe. Sibling-prefix path traversal
  (`studio_data_evil/`) fixed with `Path.is_relative_to` in artifact serving
  and voice-transcribe.
- **Dashboard escaping**: dynamic values interpolated into inline `onclick`
  JS strings (entity-decoding breakout) replaced with `data-*` attributes +
  one delegated listener; brand strings HTML-escaped; API token embedded as
  a JSON literal with `<` neutralised. (Architecture Studio emits JSON,
  frames and MP4 — no HTML surface of its own; its values flow through the
  escaped dashboard.)
- **CLI allowlists** (`zero/cli.py`): explicit `COMMANDS` tuple checked in
  `main()`; `choices` for `--kind`/`--capability`; bounded ints for
  frames/width/height/rate/port/fps; positive `--timeout`; loopback-only
  `web --host`; `--options` JSON errors reported as clean `ZeroError`.
- **Tests**: `tests/test_zero_phase2.py` — 23 regression tests (packaging/
  SBOM/version sync, discovery prerequisites, CLI rejection, token/origin/
  rate-limit/headers, traversal, REST validation, escaping). Full suite:
  252 passed (229 baseline re-verified before changes + 23 new).

## 2.0.0 (2026-12-12)

Multi-agent platform: 13 studios/agents, workflow engine, scripted
Hook→Lock-in→Body→Rehook→Closing→CTA videos with template cards and
generated backgrounds, offline voice (SAPI + faster-whisper), final-quality
3D character preset, self-produced tutorial video. 229 tests.
