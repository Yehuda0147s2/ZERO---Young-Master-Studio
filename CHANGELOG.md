# Changelog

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
