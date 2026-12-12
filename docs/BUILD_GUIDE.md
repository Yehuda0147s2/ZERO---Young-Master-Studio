# Build Guide — ZERO 2.0

**ZERO — YOUNG MASTER 3D STUDIO** · Created under YoungKush Studio M.A.

There is no compile step; "build" = verify the interpreter, dependencies and
toolchain, then run. Everything is local.

## Prerequisites

- Windows + PowerShell
- Python venv at `..\YoungKushVideoStudio\.venv` (Python 3.12.16) with
  numpy, Pillow, PyYAML, Flask already installed (no pip — do not install)
- FFmpeg/FFprobe 8.0 on PATH (or Chocolatey path; discovery is automatic)
- Optional: Ollama / llama.cpp / OpenAI-compatible endpoint for model features

## Verify

```powershell
Set-Location "C:\Users\yehud\TOOLS\ZERO"
$env:PYTHONIOENCODING="utf-8"
$py = "..\YoungKushVideoStudio\.venv\Scripts\python.exe"

& $py -m compileall -q zero processing studio.py   # syntax clean?
& $py studio.py doctor                             # ready: true ?
```

`doctor` checks ffmpeg/ffprobe, numpy/Pillow/YAML, Python ≥3.11, writable
data dir, disk space, title font, and whether any language model is
available (offline mode is a valid, fully functional state).

## Run

```powershell
& $py studio.py version
& $py studio.py studios
& $py studio.py project create "My Short"
& $py studio.py import <project-id> C:\path\to\clip.mp4 --license owned
& $py studio.py plan --kind short "A short about the sea"
& $py studio.py run --project <project-id> --kind short "A short about the sea"
& $py studio.py web          # http://127.0.0.1:8420
```

Legacy 1.x pipeline (unchanged):

```powershell
& $py main.py --all
```

## Configuration

- `zero.config.json` (repo root) — data dir + options; created by defaults.
- Env overrides: `ZERO_DATA_DIR`, `ZERO_DB_PATH`, `ZERO_PROJECTS_DIR`,
  `ZERO_OPENAI_API_KEY`, `ZERO_OPENAI_BASE_URL`, `ZERO_LLAMA_URL`,
  `ZERO_OLLAMA_MODEL` (see `.env.example`). Keys live in env only.

## Outputs

- Runtime data: `studio_data/` (DB, projects, backups).
- Project renders: `<project>/renders/`; publish drafts: `<project>/publish/`.
- Legacy builds: `output/`, `output_stock/`, `output_sample/` (1.x).
