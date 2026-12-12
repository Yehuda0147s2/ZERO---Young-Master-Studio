# Architecture — ZERO 2.0

**ZERO — YOUNG MASTER 3D STUDIO** · Created under YoungKush Studio M.A.

## Layering

```
┌─────────────────────────────────────────────────────────────┐
│ Interfaces   zero/web (Flask) · zero/cli.py · studio.py      │
├─────────────────────────────────────────────────────────────┤
│ Application  zero/app.py  ZeroStudio (single wiring point)  │
├─────────────────────────────────────────────────────────────┤
│ Orchestration zero/orchestrator.py → TaskSpec graph          │
│              zero/core/workflow.py (engine)                  │
├─────────────────────────────────────────────────────────────┤
│ Agents (13)  zero/agents/  thin adapters, msg.upstream only  │
├─────────────────────────────────────────────────────────────┤
│ Studios (13) zero/studios/  real implementations             │
├─────────────────────────────────────────────────────────────┤
│ Capability   render3d · character · compositor · render_video│
│              music · scene3d · framecheck · quality          │
│              providers/ (model adapters)                     │
├─────────────────────────────────────────────────────────────┤
│ Core         config · db (SQLite) · models · projects · assets│
└─────────────────────────────────────────────────────────────┤
   Legacy reuse (read-only): processing/ title & ASS builders  │
```

## Request flow (short kind)

1. `ZeroStudio.run(project, request, kind="short")` →
   `ZeroOrchestrator.plan()` builds a deterministic `TaskSpec` graph:
   script → timeline → character → music → video → animation →
   thumbnail → quality → publish(approval).
2. `WorkflowEngine.create()` validates the graph (unique keys, deps exist,
   acyclic) and persists workflow + task rows.
3. The runner executes ready tasks sequentially, passing each completed
   task's `output` dict to dependents as `msg.upstream[key]`.
4. Agents validate inputs, call one studio, return `AgentResult`
   (output + summary + warnings + artifacts). Warnings (e.g. offline
   template narration) surface in the report; hard failures raise
   `AgentError` (recoverable → retry to `max_attempts`).
5. `AnimationAgent` composites the character and **self-validates** the
   exported file; `QualityAgent` re-measures everything and fails the
   workflow unless verdict is PASS. `publish` pauses at an approval gate.

## Persistence

- One SQLite DB (`studio_data/zero.db`, WAL): `projects`, `assets`,
  `workflows`, `tasks`, `events`, `approvals`, `settings`, `schema_version`.
- Project folders hold portable JSON (`project.json`, `timeline.json`, …)
  through an allowlist (`PROJECT_DOCUMENTS`); media lives under
  `assets/`, renders under `renders/`.
- Every state change emits an `events` row → powers the dashboard SSE feed
  and post-crash `recover()` (RUNNING tasks requeue, RUNNING workflows pause).

## Character-in-export guarantee

- Sprites render at the exact overlay region (540×960 within 1080×1920), so
  the validator compares export pixels to a regenerated pose with no
  resampling ambiguity (only encoder noise, tolerated at 0.55 worst-match;
  measured separation ≥0.73 vs 0.0).
- `read_composition()` requires the manifest beside the video with matching
  basename — stale manifests for other files cannot silently validate.

## Providers & honesty rules

- `ZeroModelManager.select(capability)` honours a configured preference,
  else first available. `health()` never fabricates availability.
- `OfflineProvider` serves STRUCTURED template planning only and raises
  `ProviderUnavailable` for prose. Story/orchestrator model paths validate
  output (JSON shape, agent names, acyclicity) and fall back silently to the
  deterministic plan — a bad model plan is discarded, never executed.

## Failure semantics

| Situation | Behaviour |
|---|---|
| Recoverable `AgentError` | retry to `max_attempts` (default 2) |
| Permanent failure | task FAILED; dependents SKIPPED; workflow FAILED |
| Approval required | workflow WAITING_FOR_APPROVAL; `approve()` restarts runner |
| Reject | task + workflow CANCELLED |
| Cancel | checked between/within agent steps (`Cancelled`) |
| Crash/restart | `recover()` requeues RUNNING tasks, pauses workflows |
| Approval row ordering | by `rowid` (timestamps are 1-second resolution) |

## Security posture

- Web binds `127.0.0.1` by default; artifact paths confined to `data_dir`.
- API keys only from environment (`ZERO_OPENAI_API_KEY` etc.), never files.
- Deletes require explicit `confirm=True` and auto-backup first.
- No network calls except to a user-configured local model endpoint;
  `allow_network` defaults to False.
