"""Dependency-aware workflow engine.

Responsibilities:

* turn a list of :class:`TaskSpec` into persisted task rows;
* execute ready tasks in dependency order, passing outputs forward;
* retry recoverable failures up to each task's own limit;
* stop at approval gates and resume after approval;
* honour pause / resume / cancel at any point;
* recover after a crash without replaying completed work;
* produce a final report that says exactly what happened.

Execution is sequential by design. A render already saturates the CPU and
parallel agents would make failures impossible to attribute.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from ..errors import AgentError, ApprovalRequired, Cancelled, NotFound, ValidationError
from .db import Database, new_id, utcnow
from .models import (
    TERMINAL_TASK_STATES,
    TaskRecord,
    TaskSpec,
    TaskStatus,
    WorkflowRecord,
    WorkflowStatus,
)


class WorkflowEngine:
    def __init__(
        self,
        db: Database,
        registry: dict[str, Any],
        config: Any,
        studios: Any,
        providers: Any,
        projects: Any,
        assets: Any,
    ) -> None:
        self.db = db
        self.registry = registry
        self.config = config
        self.studios = studios
        self.providers = providers
        self.projects = projects
        self.assets = assets
        self._lock = threading.RLock()
        self._cancel: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}

    # ------------------------------------------------------------------ create
    def create(
        self,
        project_id: str,
        name: str,
        request: str,
        specs: list[TaskSpec],
        *,
        plan_meta: dict[str, Any] | None = None,
    ) -> str:
        if not specs:
            raise ValidationError("a workflow needs at least one task")
        keys = [s.key for s in specs]
        if len(keys) != len(set(keys)):
            raise ValidationError("duplicate task keys in workflow plan")
        known = set(keys)
        for spec in specs:
            missing = [d for d in spec.depends_on if d not in known]
            if missing:
                raise ValidationError(f"task {spec.key!r} depends on unknown task(s): {missing}")
        self._assert_acyclic(specs)
        # Phase 5: inter-agent contract check (known agents only; see
        # zero/agents/contracts.py). Imported lazily to keep core free of an
        # agents-package import at module load.
        from ..agents.contracts import validate_specs

        problems = validate_specs(specs)
        if problems:
            raise ValidationError(
                "agent contract violations: " + "; ".join(problems))

        self.projects.get(project_id)
        workflow_id = new_id("wfl")
        stamp = utcnow()
        plan = {
            "tasks": [s.to_dict() for s in specs],
            "meta": plan_meta or {},
        }
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO workflows(id, project_id, name, request, status, plan, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (workflow_id, project_id, name, request, str(WorkflowStatus.DRAFT),
                 json.dumps(plan), stamp, stamp),
            )
            for spec in specs:
                conn.execute(
                    "INSERT INTO tasks(id, workflow_id, key, agent, name, status, max_attempts, "
                    "requires_approval, depends_on, params) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        new_id("tsk"), workflow_id, spec.key, spec.agent, spec.name,
                        str(TaskStatus.PENDING), spec.max_attempts,
                        int(spec.requires_approval), json.dumps(list(spec.depends_on)),
                        json.dumps(spec.params),
                    ),
                )
        self.db.emit("workflow.created", {"name": name, "tasks": len(specs)}, project_id=project_id,
                     workflow_id=workflow_id)
        return workflow_id

    @staticmethod
    def _assert_acyclic(specs: list[TaskSpec]) -> None:
        graph = {s.key: list(s.depends_on) for s in specs}
        visiting: set[str] = set()
        done: set[str] = set()

        def visit(node: str) -> None:
            if node in done:
                return
            if node in visiting:
                raise ValidationError(f"cycle in workflow plan at task {node!r}")
            visiting.add(node)
            for dep in graph.get(node, []):
                visit(dep)
            visiting.discard(node)
            done.add(node)

        for key in graph:
            visit(key)

    # ------------------------------------------------------------------ read
    def get(self, workflow_id: str) -> WorkflowRecord:
        row = self.db.one("SELECT * FROM workflows WHERE id = ?", (workflow_id,))
        if not row:
            raise NotFound(f"workflow not found: {workflow_id}")
        return WorkflowRecord.from_row(row)

    def list(self, project_id: str | None = None, limit: int = 50) -> list[WorkflowRecord]:
        if project_id:
            rows = self.db.query(
                "SELECT * FROM workflows WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
                (project_id, limit),
            )
        else:
            rows = self.db.query("SELECT * FROM workflows ORDER BY created_at DESC LIMIT ?", (limit,))
        return [WorkflowRecord.from_row(r) for r in rows]

    def tasks(self, workflow_id: str) -> list[TaskRecord]:
        rows = self.db.query(
            "SELECT * FROM tasks WHERE workflow_id = ? ORDER BY rowid ASC", (workflow_id,)
        )
        return [TaskRecord.from_row(r) for r in rows]

    def task(self, task_id: str) -> TaskRecord:
        row = self.db.one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        if not row:
            raise NotFound(f"task not found: {task_id}")
        return TaskRecord.from_row(row)

    def plan(self, workflow_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT plan FROM workflows WHERE id = ?", (workflow_id,))
        return json.loads(row["plan"]) if row else {}

    def trace(self, workflow_id: str) -> dict[str, Any]:
        """Orchestration trace: the agent communication graph of a workflow.

        Per step: declared contract (provides/soft requires), the output keys
        actually observed, direct consumers, status and timings. Declared
        vs observed ``provides`` makes contract drift visible after a run.
        """
        from ..agents.contracts import contract_for

        wf = self.get(workflow_id)
        tasks = self.tasks(workflow_id)
        consumers: dict[str, list[str]] = {}
        for task in tasks:
            for dep in task.depends_on:
                consumers.setdefault(dep, []).append(task.key)
        steps: list[dict[str, Any]] = []
        for task in tasks:
            contract = contract_for(task.agent)
            steps.append({
                "key": task.key,
                "agent": task.agent,
                "name": task.name,
                "status": str(task.status),
                "attempts": task.attempts,
                "depends_on": list(task.depends_on),
                "consumers": sorted(consumers.get(task.key, [])),
                "declared_provides": sorted(contract.provides) if contract else None,
                "observed_provides": (
                    sorted(task.output) if isinstance(task.output, dict) else []),
                "soft_requires": (
                    {k: sorted(v) for k, v in contract.soft_requires.items()}
                    if contract else {}),
                "started_at": task.started_at,
                "finished_at": task.finished_at,
                "summary": task.summary,
                "error": task.error,
                "artifacts": len(task.artifacts or []),
            })
        return {
            "workflow_id": wf.id,
            "name": wf.name,
            "status": str(wf.status),
            "project_id": wf.project_id,
            "steps": steps,
        }

    # ------------------------------------------------------------------ run
    def start(self, workflow_id: str) -> threading.Thread:
        with self._lock:
            existing = self._threads.get(workflow_id)
            if existing and existing.is_alive():
                return existing
            self._set_status(workflow_id, WorkflowStatus.RUNNING, started_at=True)
            self._cancel[workflow_id] = threading.Event()
            thread = threading.Thread(
                target=self._run_loop, args=(workflow_id,), name=f"zero-{workflow_id}", daemon=True
            )
            self._threads[workflow_id] = thread
            thread.start()
            return thread

    def run(self, workflow_id: str, *, timeout: float | None = None) -> dict[str, Any]:
        """Run synchronously (CLI path). Returns the final report."""
        thread = self.start(workflow_id)
        thread.join(timeout)
        return self.report(workflow_id)

    def wait(self, workflow_id: str, timeout: float = 60.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.get(workflow_id).status not in (WorkflowStatus.RUNNING,):
                return True
            time.sleep(0.1)
        return False

    # ------------------------------------------------------------------ control
    def pause(self, workflow_id: str) -> None:
        wf = self.get(workflow_id)
        if wf.status != WorkflowStatus.RUNNING:
            raise ValidationError(f"cannot pause a {wf.status} workflow")
        self._set_status(workflow_id, WorkflowStatus.PAUSED)
        self.db.emit("workflow.paused", {}, workflow_id=workflow_id, project_id=wf.project_id)

    def resume(self, workflow_id: str) -> threading.Thread | None:
        wf = self.get(workflow_id)
        if wf.status not in (WorkflowStatus.PAUSED, WorkflowStatus.WAITING_FOR_APPROVAL):
            raise ValidationError(f"cannot resume a {wf.status} workflow")
        if wf.status == WorkflowStatus.WAITING_FOR_APPROVAL:
            pending = [t for t in self.tasks(workflow_id) if t.status == TaskStatus.WAITING_FOR_APPROVAL]
            if pending:
                raise ApprovalRequired(
                    f"task {pending[0].name!r} still needs approval; approve it first"
                )
        return self.start(workflow_id)

    def cancel(self, workflow_id: str) -> None:
        wf = self.get(workflow_id)
        if wf.status in (WorkflowStatus.COMPLETED, WorkflowStatus.CANCELLED):
            return
        event = self._cancel.get(workflow_id)
        if event:
            event.set()
        self._set_status(workflow_id, WorkflowStatus.CANCELLED, finished_at=True)
        for task in self.tasks(workflow_id):
            if task.status in (TaskStatus.PENDING, TaskStatus.RUNNING, TaskStatus.WAITING_FOR_APPROVAL):
                self._update_task(task.id, status=TaskStatus.CANCELLED, finished_at=True)
        self.db.emit("workflow.cancelled", {}, workflow_id=workflow_id, project_id=wf.project_id)

    def approve(self, task_id: str, note: str = "") -> TaskRecord:
        task = self.task(task_id)
        if task.status != TaskStatus.WAITING_FOR_APPROVAL:
            raise ValidationError(f"task {task.name!r} is {task.status}, not awaiting approval")
        stamp = utcnow()
        self.db.execute(
            "INSERT INTO approvals(id, workflow_id, task_id, status, note, created_at, decided_at) "
            "VALUES (?, ?, ?, 'approved', ?, ?, ?)",
            (new_id("apr"), task.workflow_id, task_id, note, stamp, stamp),
        )
        self._update_task(task_id, status=TaskStatus.PENDING)
        self._set_status(task.workflow_id, WorkflowStatus.RUNNING)
        self.db.emit("task.approved", {"task": task.name, "note": note}, workflow_id=task.workflow_id,
                     task_id=task_id)
        # The runner thread exited when it hit the approval gate; restart it so
        # the approved task actually executes. start() is a no-op if a runner is
        # somehow still alive.
        self.start(task.workflow_id)
        return self.task(task_id)

    def reject(self, task_id: str, note: str = "") -> TaskRecord:
        task = self.task(task_id)
        if task.status != TaskStatus.WAITING_FOR_APPROVAL:
            raise ValidationError(f"task {task.name!r} is {task.status}, not awaiting approval")
        stamp = utcnow()
        self.db.execute(
            "INSERT INTO approvals(id, workflow_id, task_id, status, note, created_at, decided_at) "
            "VALUES (?, ?, ?, 'rejected', ?, ?, ?)",
            (new_id("apr"), task.workflow_id, task_id, note, stamp, stamp),
        )
        self._update_task(task_id, status=TaskStatus.CANCELLED, error=note or "rejected by user",
                          finished_at=True)
        self._set_status(task.workflow_id, WorkflowStatus.CANCELLED, finished_at=True)
        self.db.emit("task.rejected", {"task": task.name, "note": note},
                     workflow_id=task.workflow_id, task_id=task_id)
        return self.task(task_id)

    def approvals(self, workflow_id: str) -> list[dict[str, Any]]:
        return self.db.query(
            "SELECT * FROM approvals WHERE workflow_id = ? ORDER BY created_at DESC", (workflow_id,)
        )

    # ------------------------------------------------------------------ recovery
    def recover(self) -> dict[str, int]:
        """Put interrupted work back into a resumable state after a restart."""
        recovered_tasks = 0
        recovered_workflows = 0
        for row in self.db.query("SELECT id FROM tasks WHERE status = ?", (str(TaskStatus.RUNNING),)):
            self._update_task(row["id"], status=TaskStatus.PENDING, progress=0.0, error="interrupted; requeued")
            recovered_tasks += 1
        for row in self.db.query("SELECT id FROM workflows WHERE status = ?", (str(WorkflowStatus.RUNNING),)):
            self._set_status(row["id"], WorkflowStatus.PAUSED)
            self.db.emit("workflow.recovered", {"tasks": recovered_tasks}, workflow_id=row["id"])
            recovered_workflows += 1
        return {"tasks": recovered_tasks, "workflows": recovered_workflows}

    # ------------------------------------------------------------------ loop
    def _run_loop(self, workflow_id: str) -> None:
        try:
            while True:
                wf = self.get(workflow_id)
                if wf.status in (WorkflowStatus.PAUSED, WorkflowStatus.CANCELLED,
                                 WorkflowStatus.COMPLETED, WorkflowStatus.FAILED,
                                 WorkflowStatus.WAITING_FOR_APPROVAL):
                    return
                tasks = self.tasks(workflow_id)
                if all(t.status in TERMINAL_TASK_STATES for t in tasks):
                    failed = [t for t in tasks if t.status == TaskStatus.FAILED]
                    final = WorkflowStatus.FAILED if failed else WorkflowStatus.COMPLETED
                    self._set_status(workflow_id, final, finished_at=True,
                                     error=failed[0].error if failed else "")
                    self.db.emit("workflow.finished", {"status": str(final)},
                                 workflow_id=workflow_id, project_id=wf.project_id)
                    return

                progressed = False
                for task in tasks:
                    if self.get(workflow_id).status != WorkflowStatus.RUNNING:
                        return
                    if task.status != TaskStatus.PENDING:
                        continue
                    dependency_states = {t.key: t.status for t in self.tasks(workflow_id)}
                    blocked = [
                        d for d in task.depends_on
                        if dependency_states.get(d) in
                        (TaskStatus.FAILED, TaskStatus.SKIPPED, TaskStatus.CANCELLED)
                    ]
                    if blocked:
                        self._update_task(
                            task.id, status=TaskStatus.SKIPPED, finished_at=True,
                            error=f"upstream task(s) did not complete: {', '.join(blocked)}",
                        )
                        self.db.emit("task.skipped", {"task": task.name, "blocked_by": blocked},
                                     workflow_id=workflow_id, task_id=task.id)
                        progressed = True
                        continue
                    ready = all(
                        dependency_states.get(d) == TaskStatus.COMPLETED for d in task.depends_on
                    )
                    if not ready:
                        continue
                    if task.requires_approval and not self._approved(task.id):
                        self._update_task(task.id, status=TaskStatus.WAITING_FOR_APPROVAL)
                        self.db.execute(
                            "INSERT INTO approvals(id, workflow_id, task_id, status, created_at) "
                            "VALUES (?, ?, ?, 'pending', ?)",
                            (new_id("apr"), workflow_id, task.id, utcnow()),
                        )
                        self._set_status(workflow_id, WorkflowStatus.WAITING_FOR_APPROVAL)
                        self.db.emit("task.awaiting_approval", {"task": task.name},
                                     workflow_id=workflow_id, task_id=task.id, project_id=wf.project_id)
                        return
                    self._execute(workflow_id, task)
                    progressed = True
                    break
                if not progressed:
                    # Nothing runnable and nothing terminal: a dependency never resolved.
                    pending = [t for t in self.tasks(workflow_id) if t.status == TaskStatus.PENDING]
                    if pending:
                        for task in pending:
                            self._update_task(task.id, status=TaskStatus.SKIPPED, finished_at=True,
                                              error="dependencies never satisfied")
                        self._set_status(workflow_id, WorkflowStatus.FAILED, finished_at=True,
                                         error="workflow stalled on unsatisfied dependencies")
                    return
        except Exception as exc:  # noqa: BLE001 - the runner must never die silently
            self._set_status(workflow_id, WorkflowStatus.FAILED, finished_at=True, error=str(exc))
            self.db.emit("workflow.error", {"error": str(exc)}, workflow_id=workflow_id)

    # ------------------------------------------------------------------ execute
    def _execute(self, workflow_id: str, task: TaskRecord) -> None:
        agent = self.registry.get(task.agent)
        if agent is None:
            self._update_task(task.id, status=TaskStatus.FAILED, finished_at=True,
                              error=f"no agent registered as {task.agent!r}")
            return

        upstream = {
            t.key: t.output for t in self.tasks(workflow_id)
            if t.key in task.depends_on and t.output
        }
        wf = self.get(workflow_id)
        message = TaskMessageFactory.build(workflow_id, task, wf, upstream)

        cancel_event = self._cancel.setdefault(workflow_id, threading.Event())

        def log(message_text: str, level: str = "info") -> None:
            self.db.emit("agent.log", {"message": message_text, "level": level},
                         workflow_id=workflow_id, task_id=task.id, project_id=wf.project_id)

        def progress(value: float, stage: str = "") -> None:
            self._update_task(task.id, progress=max(0.0, min(1.0, value)))
            self.db.emit("task.progress", {"progress": value, "stage": stage},
                         workflow_id=workflow_id, task_id=task.id)

        context = AgentContextFactory.build(
            self, workflow_id=workflow_id, project_id=wf.project_id, task_id=task.id,
            log=log, progress=progress, is_cancelled=cancel_event.is_set,
        )

        max_attempts = max(1, task.max_attempts or 1)
        for attempt in range((task.attempts or 0) + 1, max_attempts + 1):
            if cancel_event.is_set():
                self._update_task(task.id, status=TaskStatus.CANCELLED, finished_at=True,
                                  error="cancelled by user")
                return
            self._update_task(task.id, status=TaskStatus.RUNNING, attempts=attempt, error="",
                              started_at=True)
            self.db.emit("task.started", {"task": task.name, "attempt": attempt},
                         workflow_id=workflow_id, task_id=task.id, project_id=wf.project_id)
            try:
                result = agent.run(message, context)
                self._update_task(
                    task.id, status=TaskStatus.COMPLETED, progress=1.0, finished_at=True,
                    output=result.output, summary=result.summary,
                    warnings=result.warnings, artifacts=result.artifacts,
                )
                self.db.emit("task.completed", {"task": task.name, "summary": result.summary},
                             workflow_id=workflow_id, task_id=task.id, project_id=wf.project_id)
                # Phase 5 handoff record: who produced what (keys only, never
                # values) and which tasks will consume it. Makes the agent
                # communication graph auditable from the event log.
                consumers = sorted(
                    t.key for t in self.tasks(workflow_id) if task.key in t.depends_on)
                self.db.emit("agent.handoff", {
                    "task": task.name, "key": task.key, "agent": task.agent,
                    "provides": sorted(result.output) if isinstance(result.output, dict) else [],
                    "consumers": consumers,
                }, workflow_id=workflow_id, task_id=task.id, project_id=wf.project_id)
                return
            except Cancelled:
                self._update_task(task.id, status=TaskStatus.CANCELLED, finished_at=True,
                                  error="cancelled by user")
                return
            except ApprovalRequired as exc:
                self._update_task(task.id, status=TaskStatus.WAITING_FOR_APPROVAL, error=str(exc))
                self._set_status(workflow_id, WorkflowStatus.WAITING_FOR_APPROVAL)
                return
            except AgentError as exc:
                recoverable = exc.recoverable
                if recoverable and attempt < max_attempts and not cancel_event.is_set():
                    self.db.emit("task.retry", {"task": task.name, "attempt": attempt,
                                                "error": str(exc)},
                                 workflow_id=workflow_id, task_id=task.id)
                    time.sleep(min(0.5 * attempt, 2.0))
                    continue
                self._fail(task.id, workflow_id, str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - unexpected agent crash
                self._fail(task.id, workflow_id, f"{type(exc).__name__}: {exc}")
                return

    def _fail(self, task_id: str, workflow_id: str, error: str) -> None:
        self._update_task(task_id, status=TaskStatus.FAILED, finished_at=True, error=error)
        self.db.emit("task.failed", {"error": error}, workflow_id=workflow_id, task_id=task_id)

    # ------------------------------------------------------------------ helpers
    def _approved(self, task_id: str) -> bool:
        # Order by rowid (insertion order). created_at has only 1-second
        # resolution, so a pending row and its approval can share a timestamp
        # and created_at ordering would be arbitrary.
        row = self.db.one(
            "SELECT status FROM approvals WHERE task_id = ? ORDER BY rowid DESC LIMIT 1",
            (task_id,),
        )
        return bool(row and row["status"] == "approved")

    def _update_task(self, task_id: str, **fields: Any) -> None:
        allowed = {
            "status", "progress", "attempts", "error", "summary", "warnings", "artifacts",
            "output", "started_at", "finished_at",
        }
        sets: list[str] = []
        params: list[Any] = []
        for key, value in fields.items():
            if key not in allowed:
                raise ValidationError(f"cannot update task field {key!r}")
            if key == "status":
                value = str(value)
            elif key in {"warnings", "artifacts", "output"}:
                value = json.dumps(value)
            elif key == "started_at":
                key = "started_at"
                value = utcnow() if value is True else value
            elif key == "finished_at":
                value = utcnow() if value is True else value
            sets.append(f"{key} = ?")
            params.append(value)
        if not sets:
            return
        params.append(task_id)
        self.db.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE id = ?", params)

    def _set_status(
        self,
        workflow_id: str,
        status: WorkflowStatus,
        *,
        started_at: bool = False,
        finished_at: bool = False,
        error: str = "",
    ) -> None:
        sets = ["status = ?", "updated_at = ?"]
        params: list[Any] = [str(status), utcnow()]
        if started_at:
            sets.append("started_at = ?")
            params.append(utcnow())
        if finished_at:
            sets.append("finished_at = ?")
            params.append(utcnow())
        if error:
            sets.append("error = ?")
            params.append(error)
        params.append(workflow_id)
        self.db.execute(f"UPDATE workflows SET {', '.join(sets)} WHERE id = ?", params)

    # ------------------------------------------------------------------ report
    def report(self, workflow_id: str) -> dict[str, Any]:
        wf = self.get(workflow_id)
        tasks = self.tasks(workflow_id)
        return {
            "workflow": wf.to_dict(),
            "plan": self.plan(workflow_id),
            "tasks": [t.to_dict() for t in tasks],
            "counts": {
                str(state): sum(1 for t in tasks if t.status == state) for state in TaskStatus
            },
            "artifacts": [a for t in tasks for a in t.artifacts],
            "warnings": [w for t in tasks for w in t.warnings],
            "errors": [{"task": t.name, "agent": t.agent, "error": t.error}
                       for t in tasks if t.error],
            "done": wf.status in (WorkflowStatus.COMPLETED, WorkflowStatus.FAILED,
                                 WorkflowStatus.CANCELLED),
        }


class TaskMessageFactory:
    """Keeps agent/base import concerns out of the engine body."""

    @staticmethod
    def build(workflow_id: str, task: TaskRecord, wf: Any, upstream: dict[str, Any]) -> Any:
        from ..agents.base import TaskMessage

        return TaskMessage(
            workflow_id=workflow_id,
            task_id=task.id,
            task_key=task.key,
            agent=task.agent,
            action=task.agent,
            request=wf.request,
            project_id=wf.project_id,
            params=dict(task.params),
            upstream=upstream,
            options={"kind": (task.params or {}).get("kind", "")},
        )


class AgentContextFactory:
    @staticmethod
    def build(engine: WorkflowEngine, **kwargs: Any) -> Any:
        from ..agents.base import AgentContext

        return AgentContext(
            config=engine.config,
            db=engine.db,
            projects=engine.projects,
            assets=engine.assets,
            providers=engine.providers,
            studios=engine.studios,
            **kwargs,
        )
