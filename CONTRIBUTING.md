# Contributing — ZERO

**ZERO — YOUNG MASTER 3D STUDIO** · Created under YoungKush Studio M.A.

## Ground rules

1. **Working software only.** Every change must keep `unittest discover`
   green (163 tests). Run it before and after.
2. **No fabricated capability.** Studio `status()` must tell the truth; docs
   must not claim features that aren't wired. If a provider/tool is absent,
   degrade honestly (offline templates, explicit placeholders).
3. **No silent destruction.** Deletes/publishes/overwrites require explicit
   confirmation paths (`confirm=True`, approval records). Never auto-publish.
4. **Licensed media only.** Generated music carries provenance; third-party
   media needs licence + attribution metadata. Never imitate a living
   artist's voice; never reproduce copyrighted songs.
5. **Character in export.** Any change to overlay/validator must preserve the
   PASS-on-export / FAIL-on-uncomposited pair of tests.

## Workflow

1. Read `AGENTS.md` (boundaries) and `docs/DEVELOPMENT_GUIDE.md`.
2. Smallest change that works; prefer editing over new files.
3. Add/adjust tests in the matching `tests/test_zero_*.py` file.
4. Update `docs/PROJECT_STATUS.md` (files changed, tests, known issues).
5. `C:\Users\yehud\TOOLS` is not a git repo — there is no commit step;
   keep changes on disk and note them in the status doc.

## Style

- Python 3.12, `from __future__ import annotations`, type hints on public APIs.
- Stdlib first; no new dependencies (the venv has no pip).
- Agents stay thin; logic lives in studios; engine stays in `core/`.
- User-facing surfaces carry the brand lines (product + credit).
