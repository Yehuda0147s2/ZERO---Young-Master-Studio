# Implementation Plan — ZERO 2.0 "Young Master 3D Studio"

**ZERO — YOUNG MASTER 3D STUDIO** · Created under YoungKush Studio M.A.

Each phase ends in working, tested software. The legacy 1.x pipeline
(`main.py` + `processing/`) is preserved untouched throughout.

## Phase 0 — Discovery ✅

- Inspected workspace, toolchain (by probe/import, not assumption), and the
  existing `processing/` API surface. Produced `docs/PHASE0_HEALTH_REPORT.md`.
- Decision: Python + Flask + CLI (no Blender/Android exists on this machine);
  ship an owned numpy software rasteriser instead of faking 3D.

## Phase 1 — Core platform ✅

- `zero/core/`: `ZeroConfig` (JSON + `ZERO_*` env), SQLite `Database`
  (WAL, migrations, event log), dataclass models, `ProjectManager`
  (folders, allowlisted JSON docs, zip backup/restore), `AssetLibrary`
  (SHA-256 dedupe import, probe, verify, orphans).
- `zero/core/workflow.py`: sequential dependency-aware engine — create with
  cycle/dependency validation, threaded start/run, pause/resume/cancel,
  approval gates with persistent decisions, recoverable-error retry,
  skip-on-failed-upstream, crash `recover()`.

## Phase 2 — Rendering capability ✅

- `zero/render3d.py`: triangle-box/hinged-limb meshes, perspective camera,
  z-buffer rasteriser, Lambert shading, back-face culling, silhouette outline.
- `zero/character.py`: Young Master spec (palette, stride/bob), walk/idle
  poses, pooled sprite-sheet writer with manifest.
- `zero/compositor.py`: exact-length FFmpeg overlay at full sprite region +
  **presence validator** (reopens export, pixel-compares vs regenerated pose).
- `zero/render_video.py`: vertical renderer reusing 1.x title/ASS builders.
- `zero/music.py`: sample-free procedural beds with provenance manifest.
- `zero/scene3d.py`: data-driven architecture scenes → orbit renders.
- `zero/quality.py` + `framecheck.py`: Quality Centre gate.

## Phase 3 — Providers, studios, agents, orchestrator ✅

- `zero/providers/`: Ollama, OpenAI-compatible (env-only key), llama.cpp,
  and an offline provider that refuses to fabricate text. Manager routes by
  capability with cheap `health()`.
- `zero/studios/`: 13 studios with truthful `status()` (assets, timeline,
  story, character, animation, video, music, education, architecture,
  thumbnail, subtitle, publish, quality).
- `zero/agents/`: 13 thin specialists; no agent-to-agent calls.
- `zero/orchestrator.py`: deterministic plans for short/education/music/
  architecture/character/custom; optional model plan, schema-validated,
  discarded if invalid. Publish step requires approval.
- `zero/app.py`: `ZeroStudio` container used by CLI and web alike.

## Phase 4 — Interfaces ✅

- `zero/web/`: Flask dashboard (branded) + JSON API (projects, assets,
  workflows, approvals, events, SSE stream, providers, studios, doctor) with
  data-dir-restricted artifact serving; binds 127.0.0.1 by default.
- `zero/cli.py` + `studio.py`: doctor / studios / providers / project /
  import / plan / run / status / workflows / quality / character / web.

## Phase 5 — Tests & docs ✅

- 73 new stdlib-`unittest` tests (core, workflow incl. retry/approval/
  cancel/recovery/cycles, providers, studios, orchestrator, renderer,
  character overlay→validator PASS/FAIL, web routes, full-pipeline e2e).
  Full suite: **163 tests OK**.
- Docs: `AGENTS.md`, health report, this plan, architecture, guides, status,
  licences, `.env.example`, `zero.config.json`.

## Bugs found by the new tests (fixed)

1. `WorkflowEngine.approve()` never restarted the runner → approved
   workflows stalled. Fixed: restart on approve.
2. Approval ordering tied on 1-second timestamps → re-gating loop. Fixed:
   order by `rowid`.
3. Test/API mismatches (RGBA sprites, manifest-beside-video rule,
   `ProviderStatus` fields) — corrected tests to the real contracts.

## Explicitly out of scope (by constraints, not oversight)

- Blender/Android builds (toolchains absent).
- Real publishing/upload (draft-only by policy; no credentials).
- Speech synthesis/transcription providers (none configured; captions are
  user-supplied data).
- Artist-voice imitation or copyrighted-music reproduction (prohibited).
