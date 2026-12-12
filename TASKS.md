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
- [ ] **Phase 3 — Database integrity & backups**
- [ ] **Phase 4 — Continuous integration**
- [ ] **Phase 5 — Agent orchestration & communication**
- [ ] **Phase 6 — Production Director**
- [ ] **Phase 7 — Shared production timeline**
- [ ] **Phase 8 — Young Master character intelligence**
- [ ] **Phase 9 — Video & Shorts pipeline**
- [ ] **Phase 10 — Music Studio**
- [ ] **Phase 11 — Learning Intelligence**
- [ ] **Phase 12 — 3D & Architecture Studio**
- [ ] **Phase 13 — Provider Registry**
- [ ] **Phase 14 — Command Center integration**
- [ ] **Phase 15 — Performance optimization**
- [ ] **Phase 16 — End-to-end testing & release**
