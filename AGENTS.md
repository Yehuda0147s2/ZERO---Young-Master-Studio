# ZERO — Young Master 3D Studio

> **ZERO — YOUNG MASTER 3D STUDIO**
> Created under YoungKush Studio M.A.

## Purpose

ZERO 2.0 is a local-first, modular **multi-agent creative platform** for
vertical video. It began as a Python CLI pipeline that turned authorised
footage into 1080×1920 Shorts (`main.py` + `processing/`), and has grown into a
platform with **13 studios**, **13 specialist agents**, a deterministic
orchestrator, a persistent workflow engine (SQLite), a Quality Centre, a web
dashboard, and a CLI — all offline-capable.

Hard rules (non-negotiable, enforced in code):

- **The 3D character must be in the exported video.** Every character composite
  is verified by reopening the exported file and pixel-comparing the character
  region against a regenerated pose (`zero/compositor.py`). If the check fails,
  the task fails. No preview-only characters.
- **No fabricated content.** With no language model installed, ZERO uses
  template/planner output with explicit placeholders. It never invents facts,
  statistics, quotes, citations, or "AI" text.
- **No silent publishing, deletion, or overwrite.** Publishing is draft-only
  (there is no upload code path), requires a human approval recorded in the
  workflow engine, and agents must never delete projects silently.
- **Licensed media only.** Music is synthesised locally with a provenance
  manifest; footage carries licence/attribution metadata. ZERO never imitates
  a living artist's voice and never reproduces copyrighted songs.
- **Draft metadata only.** Nothing is published from inside ZERO.

## Structure

```
ZERO/
├── main.py               # ZERO 1.x CLI pipeline (unchanged, still verified)
├── processing/           # 1.x engine: config, editor, subtitles, downloader…
├── studio.py             # ZERO 2.0 entry point (CLI shim → zero.cli)
├── zero/                 # 2.0 platform package
│   ├── app.py            #   ZeroStudio service container (single wiring point)
│   ├── cli.py            #   CLI: doctor/studios/projects/plan/run/status/web…
│   ├── orchestrator.py   #   Request → TaskSpec plan (deterministic first)
│   ├── render3d.py       #   numpy software rasteriser (z-buffer, Lambert)
│   ├── character.py      #   Young Master mesh, pose sheet, spec
│   ├── compositor.py     #   FFmpeg overlay + presence validator
│   ├── render_video.py   #   vertical short renderer (title/caption/music)
│   ├── music.py          #   sample-free procedural music + provenance
│   ├── scene3d.py        #   architecture scenes → orbit renders
│   ├── framecheck.py     #   frame sampling: bars, exposure, caption band
│   ├── quality.py        #   Quality Centre (gate for every deliverable)
│   ├── errors.py         #   ZeroError hierarchy
│   ├── core/             #   config, db (SQLite+WAL), models, projects, assets, workflow
│   ├── providers/        #   Ollama / OpenAI-compatible / llama.cpp / Windows SAPI TTS / Piper TTS (opt-in) / faster-whisper STT / offline
│   ├── studios/          #   13 studios (real implementations)
│   ├── agents/           #   13 specialist agents (thin adapters over studios)
│   └── web/              #   Flask dashboard + JSON API + SSE events
├── sources/clips.yaml    # 1.x CC-licensed clip list (unchanged)
├── tests/                # unittest suites (474 tests, incl. acceptance A–G + voice/voiceover/tutorial/scripted/phases 2–16 + hardening + video upgrade + cpp styles + timeline panel + Piper provider + scripted education + operator cards + character panel + model/narrate routing + model-graph validation + doctor storage + pro GUI redesign + friendly GUI pass)
├── docs/                 # health report, architecture, guides, status
└── studio_data/          # runtime data (DB, projects) — git-ignored
```

## Technologies

- **Python 3.12** (venv: `..\YoungKushVideoStudio\.venv\Scripts\python.exe`;
  system `python` is an unusable WindowsApps shim).
- numpy, Pillow, PyYAML, Flask 3.1 — installed in the venv. **No pip in the
  venv**: do not attempt `pip install`; build only with what's present.
- FFmpeg/FFprobe 8.0 (Chocolatey) for rendering, overlay, probing, loudness.
- SQLite (WAL) via stdlib `sqlite3`. No ORM.
- Optional: Ollama / llama.cpp / OpenAI-compatible endpoint via env vars.
  Absent by default → offline template planning (fully functional).
- No Blender, no Android SDK, no Rust/Go toolchains on this machine — hence a
  **numpy software rasteriser** instead of a 3D engine dependency.

## Conventions

- **Studios** hold implementations; **agents** are thin validating adapters
  (`zero/agents/specialists.py`). Agents never call each other — dependencies
  arrive as `msg.upstream` outputs.
- Workflow execution is **sequential by design** (a render saturates the CPU;
  parallel agents make failures unattributable).
- `ProjectManager.write_json` only allows `PROJECT_DOCUMENTS` filenames —
  a bad agent cannot scribble over project metadata.
- Character default placement: centred horizontally, feet above the caption
  band (`zero/compositor.py:default_region`).
- Render defaults: 1080×1920, 30 fps, libx264 CRF 18 preset medium, AAC 192k
  (first encode); the character overlay is a near-transparent CRF 16 pass
  with audio stream-copy and `+faststart`, and every export writes a
  `<stem>.poster.png` frame beside the video.
- All new JSON documents go through `write_json` (allowlist). Schema changes
  go through `MIGRATIONS` in `zero/core/db.py` — append, never edit history.
- Branding on major surfaces: `ZERO — YOUNG MASTER 3D STUDIO` /
  `Created under YoungKush Studio M.A.`

## Build / test commands

Run from `C:\Users\yehud\TOOLS\ZERO`:

```powershell
$env:PYTHONIOENCODING="utf-8"
$py = "..\YoungKushVideoStudio\.venv\Scripts\python.exe"

& $py -m compileall -q zero processing studio.py     # syntax check
& $py -m unittest discover -s tests -t .             # full suite (474 tests)
& $py tools/run_ci.py                                 # local CI gate (compile + suite + ci-report.json)
& $py studio.py tutorial                             # narrated tutorial video (self-produced)
& $py studio.py doctor                               # toolchain + readiness
& $py studio.py web                                  # dashboard on 127.0.0.1:8420
& $py main.py --all                                  # legacy 1.x pipeline
```

## Module boundaries

- `zero/core/` — persistence & engine only. No rendering, no HTTP.
- `zero/studios/` — capabilities. May call FFmpeg/numpy. Must report truthful
  `status()` (never claim a capability that isn't wired).
- `zero/agents/` — workflow-facing validation + studio calls. No business
  logic beyond input checks and result shaping.
- `zero/web/` — thin HTTP client over `ZeroStudio`. Artifact serving is
  restricted to `config.data_dir`.
- `zero/providers/` — model adapters. Offline provider **must refuse** to
  fabricate text (`ProviderUnavailable`); planners fall back to templates.
- `processing/` — legacy 1.x engine. ZERO 2.0 reuses its title-card and
  caption builders read-only; do not modify its behaviour for 2.0 features.

## Limitations (honest)

- The 3D renderer is a small CPU rasteriser (~0.4–0.6 s/frame at sprite size):
  no textures, no shadows, Lambert shading only. It is real geometry, not AAA.
- Voice is offline and Windows-only: TTS uses installed SAPI system voices
  (`windows_sapi`; no voice cloning), STT uses faster-whisper with a cached
  model (`tiny.en` default, `base` also cached on the development
  machine; uncached models refuse unless
  `ZERO_STT_ALLOW_DOWNLOAD=1`). An opt-in Piper neural TTS provider
  (`piper_tts`) activates solely with a locally
  installed piper binary + `.onnx` voice (`ZERO_PIPER_BIN` /
  `ZERO_PIPER_VOICE`); ZERO never downloads either, and SAPI stays the
  default (a live Piper install is present on the development machine
  under `TOOLS\piper\`, verified 2026-12-14). Caption text can still be
  authored directly.
- The education/story studios supply **structure**, not facts. Every claim in
  an exported lesson must be sourced by the user.
- CC-sourced shorts upscale 1920×1080 → 1080×1920; they are softer than the
  native-vertical Pexels set. `output_sample/` is synthetic test footage.
- `C:\Users\yehud\TOOLS\ZERO` is a git repository: checkpoint `966f648` on
  `main`, Phase 2.0.1 work on branch `zero-2.0.1-stabilization`. Runtime
  data (`studio_data/`), local `config.yaml`, CC clips and logs are
  git-ignored (preserved on disk). The web bridge binds loopback by default;
  set `ZERO_API_TOKEN` to require auth, and `ZERO_WEB_ALLOW_NONLOCAL=1`
  (plus a token) to bind externally.

## Status

See `docs/PROJECT_STATUS.md` for the living status, and
`docs/PHASE0_HEALTH_REPORT.md` for the discovery inspection.
