# Phase 0 — Project Health Report

**ZERO — YOUNG MASTER 3D STUDIO** · Created under YoungKush Studio M.A.
Inspected: 2026-12-10 · Scope: discovery only (no code changed in this phase)

## Verdict

**Healthy legacy core, no platform layer.** The 1.x pipeline works and is
verified; everything multi-agent / 3D / web-shaped was greenfield. The plan
therefore *extended* rather than replaced: `processing/` and `main.py` are
untouched; the new `zero/` package reuses their proven pieces read-only.

## Existing project (`processing/` + `main.py`)

| Area | State |
|---|---|
| Config/clip validation, rights guard rails | ✅ tested (90 tests) |
| Editor (crop, titles, captions, audio) | ✅ used by all builds |
| Verified builds | ✅ synthetic `output_sample/`, Pexels `output_stock/`, CC `output/` (4×12 s shorts + 48 s compilation, clean H.264/AAC decode) |
| Wikimedia CC sourcing | ✅ fixed 429 handling; 4/4 sources fetched once into `assets/cc/` with attribution |
| Frame verification tooling | ✅ `tools/check_frames.py` (titles, no bars, captions in 84–86% band) |

Known legacy caveats (documented, unchanged):

- `assets/music/synthetic_bed.wav` is a 440 Hz sine **test tone**, not music.
- `output_sample/` is synthetic footage — must never be presented as real.
- CC clips 01/03 are silent at source; their shorts are silent by design.
- Three of four CC clips are CC BY-SA 4.0; `City at night` is CC BY 3.0.

## Toolchain (verified by import/probe, not assumed)

| Tool | Available | Notes |
|---|---|---|
| Python 3.12.16 | ✅ | venv at `..\YoungKushVideoStudio\.venv`; system `python` is a broken shim; **venv has no pip** |
| numpy 2.5.5, Pillow 13, PyYAML 6, Flask 3.1.3 | ✅ | core deps present |
| FFmpeg/FFprobe 8.0 | ✅ | Chocolatey path discovered programmatically |
| Node 26, git, dotnet, pwsh | ✅ | available but not needed by the Python platform |
| Blender, Java/Android SDK, cargo, go, cmake | ❌ | **decisive**: no Blender-based 3D and no mobile target possible |
| requests/httpx, scipy, mido, pydantic, torch | ❌ | stdlib + urllib only; hence stdlib `unittest` |
| Playwright | ❌ | web verified via Flask test client instead |

## Reference implementation found

`YoungKushVideoStudio/zero_mode/` already contains an orchestrator /
model-manager / QA / jobs / DB design. Its **design** was mined (task graph,
approvals, recovery semantics); its **coupling** was not copied, and no file
there was modified.

## Gaps driving the plan

1. No 3D package → ship a small numpy software rasteriser (`zero/render3d.py`)
   and a real character mesh (`zero/character.py`); never fake 3D with images.
2. No language model → deterministic planner + template studios that refuse
   to invent facts; model planning is optional and schema-validated.
3. No publishing credentials (by design) → draft-only Publishing Studio.
4. No git repo → deliverable is working, tested files on disk.

## Risks accepted

- CPU rasteriser is slow (~0.5 s/frame) — acceptable for sprite sheets.
- Character-in-export must be *proven per render* → pixel validator gate.
- One-second timestamp resolution in SQLite → approval ordering uses `rowid`.
