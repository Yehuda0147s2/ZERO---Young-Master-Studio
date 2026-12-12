"""Workflow engine tests: create, run, retry, approval, cancel, recovery, cycles."""
from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

from zero.core.config import ZeroConfig
from zero.core.db import Database
from zero.core.projects import ProjectManager
from zero.core.assets import AssetLibrary
from zero.core.models import TaskSpec, TaskStatus, WorkflowStatus
from zero.core.workflow import WorkflowEngine
from zero.errors import AgentError, ValidationError, ApprovalRequired
from zero.agents.base import Agent, AgentContext, AgentResult, TaskMessage
from zero.providers import ZeroModelManager
from zero.studios import build_registry as build_studios


def make_app(tmp: Path):
    config = ZeroConfig.load(tmp).ensure_dirs()
    db = Database(config.db_path)
    pm = ProjectManager(db, config)
    assets = AssetLibrary(db, pm)
    providers = ZeroModelManager(config)
    studios = build_studios(projects=pm, assets=assets, config=config, providers=providers)
    project = pm.create("WF Test")
    return config, db, pm, assets, providers, studios, project


class EchoAgent(Agent):
    name = "echo"
    title = "Echo Agent"
    description = "Returns the request."
    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        ctx.progress(0.5)
        return AgentResult(output={"echo": msg.request, "params": msg.params},
                           summary="echoed")


class FlakyAgent(Agent):
    name = "flaky"
    title = "Flaky Agent"
    description = "Fails the first N times then succeeds."
    fail_times = 1
    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        self._calls = getattr(self, "_calls", 0) + 1
        if self._calls <= self.fail_times:
            raise AgentError("transient failure", recoverable=True)
        return AgentResult(output={"calls": self._calls}, summary="ok after retry")


class FailAgent(Agent):
    name = "failer"
    title = "Fail Agent"
    description = "Always fails."
    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        raise AgentError("permanent failure", recoverable=False)


class SlowAgent(Agent):
    name = "slow"
    title = "Slow Agent"
    description = "Sleeps so cancellation can be tested."
    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        for _ in range(60):
            ctx.check_cancel()
            import time as _t
            _t.sleep(0.1)
        return AgentResult(output={}, summary="done")


class TestWorkflowBasics(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.config, self.db, self.pm, self.assets, self.providers,
         self.studios, self.project) = make_app(self.root)
        self.registry = {"echo": EchoAgent(), "flaky": FlakyAgent(),
                         "failer": FailAgent(), "slow": SlowAgent()}
        self.engine = WorkflowEngine(self.db, self.registry, self.config,
                                     self.studios, self.providers, self.pm, self.assets)

    def tearDown(self):
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_create_empty_rejected(self):
        with self.assertRaises(ValidationError):
            self.engine.create(self.project.id, "Empty", "req", [])

    def test_create_missing_dep_rejected(self):
        spec = TaskSpec(key="a", agent="echo", name="A", depends_on=("missing",))
        with self.assertRaises(ValidationError):
            self.engine.create(self.project.id, "Bad dep", "req", [spec])

    def test_create_duplicate_keys_rejected(self):
        specs = [TaskSpec(key="a", agent="echo", name="A"),
                 TaskSpec(key="a", agent="echo", name="A2")]
        with self.assertRaises(ValidationError):
            self.engine.create(self.project.id, "Dup", "req", specs)

    def test_create_cycle_rejected(self):
        a = TaskSpec(key="a", agent="echo", name="A", depends_on=("b",))
        b = TaskSpec(key="b", agent="echo", name="B", depends_on=("a",))
        with self.assertRaises(ValidationError):
            self.engine.create(self.project.id, "Cycle", "req", [a, b])

    def test_run_single_task(self):
        specs = [TaskSpec(key="echo", agent="echo", name="Echo", params={"x": 1})]
        wid = self.engine.create(self.project.id, "T1", "hello", specs)
        report = self.engine.run(wid, timeout=10)
        wf = self.engine.get(wid)
        self.assertEqual(wf.status, WorkflowStatus.COMPLETED)
        tasks = self.engine.tasks(wid)
        self.assertEqual(tasks[0].status, TaskStatus.COMPLETED)
        self.assertEqual(tasks[0].output.get("echo"), "hello")

    def test_dependency_order(self):
        specs = [
            TaskSpec(key="b", agent="echo", name="B", depends_on=("a",)),
            TaskSpec(key="a", agent="echo", name="A"),
        ]
        wid = self.engine.create(self.project.id, "Order", "req", specs)
        self.engine.run(wid, timeout=10)
        tasks = {t.key: t for t in self.engine.tasks(wid)}
        self.assertEqual(tasks["a"].status, TaskStatus.COMPLETED)
        self.assertEqual(tasks["b"].status, TaskStatus.COMPLETED)

    def test_retry_on_recoverable(self):
        specs = [TaskSpec(key="flaky", agent="flaky", name="Flaky", max_attempts=3)]
        wid = self.engine.create(self.project.id, "Retry", "req", specs)
        report = self.engine.run(wid, timeout=15)
        task = self.engine.tasks(wid)[0]
        self.assertEqual(task.status, TaskStatus.COMPLETED)
        self.assertGreaterEqual(task.attempts, 2)
        self.assertEqual(task.output.get("calls"), 2)

    def test_permanent_failure_skips_dependents(self):
        specs = [
            TaskSpec(key="fail", agent="failer", name="Fail", max_attempts=1),
            TaskSpec(key="after", agent="echo", name="After", depends_on=("fail",)),
        ]
        wid = self.engine.create(self.project.id, "FailChain", "req", specs)
        report = self.engine.run(wid, timeout=10)
        tasks = {t.key: t for t in self.engine.tasks(wid)}
        self.assertEqual(tasks["fail"].status, TaskStatus.FAILED)
        self.assertEqual(tasks["after"].status, TaskStatus.SKIPPED)
        self.assertEqual(self.engine.get(wid).status, WorkflowStatus.FAILED)


class TestWorkflowApproval(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.config, self.db, self.pm, self.assets, self.providers,
         self.studios, self.project) = make_app(self.root)
        self.registry = {"echo": EchoAgent()}
        self.engine = WorkflowEngine(self.db, self.registry, self.config,
                                     self.studios, self.providers, self.pm, self.assets)

    def tearDown(self):
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_approval_gate(self):
        specs = [
            TaskSpec(key="first", agent="echo", name="First"),
            TaskSpec(key="gated", agent="echo", name="Gated",
                     depends_on=("first",), requires_approval=True),
            TaskSpec(key="last", agent="echo", name="Last", depends_on=("gated",)),
        ]
        wid = self.engine.create(self.project.id, "Gate", "please", specs)
        thread = self.engine.start(wid)
        thread.join(10)
        wf = self.engine.get(wid)
        # Should stop at approval gate
        self.assertEqual(wf.status, WorkflowStatus.WAITING_FOR_APPROVAL)
        tasks = {t.key: t for t in self.engine.tasks(wid)}
        self.assertEqual(tasks["first"].status, TaskStatus.COMPLETED)
        self.assertEqual(tasks["gated"].status, TaskStatus.WAITING_FOR_APPROVAL)
        # Approve
        self.engine.approve(tasks["gated"].id, note="looks good")
        self.assertTrue(self.engine.wait(wid, timeout=10))
        tasks = {t.key: t for t in self.engine.tasks(wid)}
        self.assertEqual(tasks["gated"].status, TaskStatus.COMPLETED)
        self.assertEqual(tasks["last"].status, TaskStatus.COMPLETED)

    def test_reject_cancels_workflow(self):
        specs = [
            TaskSpec(key="gated", agent="echo", name="Gated", requires_approval=True),
        ]
        wid = self.engine.create(self.project.id, "RejectMe", "req", specs)
        thread = self.engine.start(wid)
        thread.join(10)
        task = self.engine.tasks(wid)[0]
        self.engine.reject(task.id, note="not now")
        wf = self.engine.get(wid)
        self.assertEqual(wf.status, WorkflowStatus.CANCELLED)


class TestWorkflowCancelRecover(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.config, self.db, self.pm, self.assets, self.providers,
         self.studios, self.project) = make_app(self.root)
        self.registry = {"echo": EchoAgent(), "slow": SlowAgent()}
        self.engine = WorkflowEngine(self.db, self.registry, self.config,
                                     self.studios, self.providers, self.pm, self.assets)

    def tearDown(self):
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_cancel_running(self):
        specs = [TaskSpec(key="slow", agent="slow", name="Slow")]
        wid = self.engine.create(self.project.id, "Slow", "req", specs)
        thread = self.engine.start(wid)
        import time
        time.sleep(0.5)
        self.engine.cancel(wid)
        thread.join(5)
        wf = self.engine.get(wid)
        self.assertEqual(wf.status, WorkflowStatus.CANCELLED)

    def test_recovery_requeues(self):
        specs = [TaskSpec(key="echo", agent="echo", name="Echo")]
        wid = self.engine.create(self.project.id, "Recover", "req", specs)
        # Simulate a crash: mark task Running, workflow Running
        task = self.engine.tasks(wid)[0]
        self.engine._update_task(task.id, status=TaskStatus.RUNNING)
        self.engine._set_status(wid, WorkflowStatus.RUNNING)
        result = self.engine.recover()
        self.assertGreaterEqual(result["tasks"], 1)
        # Task should be back to Pending
        task2 = self.engine.tasks(wid)[0]
        self.assertEqual(task2.status, TaskStatus.PENDING)


class TestModelRecords(unittest.TestCase):
    """TaskRecord / WorkflowRecord round-trip via from_row."""

    def test_task_status_roundtrip(self):
        from zero.core.models import TaskRecord
        row = {
            "id": "tsk_x", "workflow_id": "wfl_y", "key": "k1", "agent": "echo",
            "name": "Echo", "status": "Completed", "progress": 1.0, "attempts": 1,
            "max_attempts": 2, "requires_approval": 0,
            "depends_on": "[]", "params": "{}", "output": "{\"a\": 1}",
            "error": "", "summary": "done", "warnings": "[]", "artifacts": "[]",
            "started_at": "2026-01-01T00:00:00Z", "finished_at": "2026-01-01T00:00:05Z",
        }
        rec = TaskRecord.from_row(row)
        self.assertEqual(rec.status, TaskStatus.COMPLETED)
        self.assertEqual(rec.output, {"a": 1})
        d = rec.to_dict()
        self.assertEqual(d["status"], "Completed")


if __name__ == "__main__":
    unittest.main()
