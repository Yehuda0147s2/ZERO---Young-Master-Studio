"""Phase 5 regression tests: agent contracts, handoff events, traces.

Covers the inter-agent communication contract registry (derived from the
specialists' actual msg.dep reads/writes), validation of every deterministic
planner kind, engine create-time enforcement for known agents (unknown
agents stay opt-in), per-completion ``agent.handoff`` events (keys only —
output values must never leak into the event log), and the orchestration
trace surfaces (engine / studio / CLI / web). All state in temp dirs.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from zero.agents.base import Agent, AgentResult, TaskMessage
from zero.agents.contracts import (
    AGENT_CONTRACTS,
    AgentContract,
    contract_for,
    validate_specs,
)
from zero.agents.specialists import SPECIALIST_AGENTS
from zero.app import ZeroStudio
from zero.cli import main as cli_main
from zero.core.models import TaskSpec, TaskStatus
from zero.core.workflow import WorkflowEngine
from zero.errors import NotFound, ValidationError
from zero.providers.base import Capability, ProviderStatus
from zero.web import create_app

_DATA_DIR_VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
                  "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")


class _EnvScrubTestCase(unittest.TestCase):
    def _scrub_env(self) -> None:
        self._saved_env = {k: os.environ.pop(k) for k in _DATA_DIR_VARS if k in os.environ}

    def _restore_env(self) -> None:
        os.environ.update(getattr(self, "_saved_env", {}))


def _spec(key: str, agent: str, deps: tuple[str, ...] = (),
          params: dict | None = None) -> TaskSpec:
    return TaskSpec(key=key, agent=agent, name=key,
                    depends_on=tuple(deps), params=dict(params or {}))


class TestContractRegistry(unittest.TestCase):
    def test_contracts_cover_exactly_the_specialist_agents(self):
        self.assertEqual(set(AGENT_CONTRACTS),
                         {cls.name for cls in SPECIALIST_AGENTS})
        self.assertEqual(len(AGENT_CONTRACTS), 13)

    def test_unknown_agent_has_no_contract(self):
        self.assertIsNone(contract_for("definitely-not-an-agent"))
        self.assertIsNotNone(contract_for("animation"))


class TestValidateSpecs(unittest.TestCase):
    def test_animation_fully_wired_is_valid(self):
        specs = [
            _spec("video", "video"),
            _spec("character", "character"),
            _spec("animation", "animation", ("video", "character")),
        ]
        self.assertEqual(validate_specs(specs), [])

    def test_animation_unwired_reports_both_groups(self):
        problems = validate_specs([_spec("animation", "animation")])
        self.assertEqual(len(problems), 2)
        self.assertTrue(any("video" in p for p in problems))
        self.assertTrue(any("character" in p for p in problems))

    def test_params_escape_satisfies_groups(self):
        specs = [_spec("animation", "animation",
                       params={"video": "clip.mp4", "sprite_dir": "/tmp/sprites"})]
        self.assertEqual(validate_specs(specs), [])

    def test_partial_wiring_reports_missing_group_only(self):
        specs = [
            _spec("video", "video"),
            _spec("animation", "animation", ("video",)),
        ]
        problems = validate_specs(specs)
        self.assertEqual(len(problems), 1)
        self.assertIn("character", problems[0])

    def test_quality_any_of_branches(self):
        arch = [_spec("architecture", "architecture"),
                _spec("quality", "quality", ("architecture",))]
        self.assertEqual(validate_specs(arch), [])
        self.assertTrue(validate_specs([_spec("quality", "quality")]))
        via_param = [_spec("quality", "quality", params={"video": "x.mp4"})]
        self.assertEqual(validate_specs(via_param), [])

    def test_publish_and_subtitle_any_of(self):
        pub = [
            _spec("video", "video"),
            _spec("character", "character"),
            _spec("animation", "animation", ("video", "character")),
            _spec("publish", "publish", ("animation",)),
        ]
        self.assertEqual(validate_specs(pub), [])
        self.assertTrue(validate_specs([_spec("publish", "publish")]))

        sub = [_spec("education", "education"),
               _spec("subtitle", "subtitle", ("education",))]
        self.assertEqual(validate_specs(sub), [])
        sub_param = [_spec("subtitle", "subtitle", params={"captions": [[0, 1, "hi"]]})]
        self.assertEqual(validate_specs(sub_param), [])

    def test_unknown_agent_is_skipped(self):
        self.assertEqual(validate_specs([_spec("x", "fake-agent")]), [])

    def test_producer_missing_hard_subkey_reported(self):
        # Task key "video" is run by the music agent, whose declared output
        # has no "video" key: animation's hard read cannot be satisfied.
        specs = [
            _spec("video", "music"),
            _spec("character", "character"),
            _spec("animation", "animation", ("video", "character")),
        ]
        problems = validate_specs(specs)
        self.assertEqual(len(problems), 1)
        self.assertIn("music", problems[0])
        self.assertIn("'video'", problems[0])

    def test_soft_requires_never_enforced(self):
        # VideoAgent reads timeline/script/education/music best-effort.
        self.assertEqual(validate_specs([_spec("video", "video")]), [])
        self.assertEqual(validate_specs([_spec("thumbnail", "thumbnail")]), [])

    def test_dict_specs_accepted(self):
        specs = [{"key": "quality", "agent": "quality",
                  "depends_on": [], "params": {}}]
        self.assertTrue(validate_specs(specs))

    def test_custom_contract_requires(self):
        contracts = {
            "up": AgentContract(agent="up", provides=frozenset({"x"})),
            "down": AgentContract(
                agent="down", provides=frozenset({"y"}),
                requires={"up": frozenset({"x"})}),
        }
        unwired = [_spec("up", "up"), _spec("down", "down")]
        self.assertTrue(validate_specs(unwired, contracts))
        wired = [_spec("up", "up"), _spec("down", "down", ("up",))]
        self.assertEqual(validate_specs(wired, contracts), [])


class TestPlannerContracts(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.studio = ZeroStudio.open(Path(self.tmp.name))

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass
        self._restore_env()

    def test_every_deterministic_kind_validates_clean(self):
        for kind in ("short", "education", "music", "architecture", "character"):
            _name, specs, _meta = self.studio.orchestrator.plan(
                "A test request", kind=kind, options={}, use_model=False)
            self.assertEqual(validate_specs(specs), [], kind)

    def test_narrated_short_validates_clean(self):
        _name, specs, _meta = self.studio.orchestrator.plan(
            "A test request", kind="short",
            options={"narration_text": "hello world"}, use_model=False)
        self.assertEqual(validate_specs(specs), [])


class _FakePlannerProvider:
    """Deterministic stand-in for a local model used as plan author."""

    id = "fake_planner"
    capabilities = (Capability.TEXT, Capability.STRUCTURED)

    def __init__(self, payload: str) -> None:
        self.payload = payload
        self.calls = 0

    def status(self):
        return ProviderStatus(True, "fake planner ok", True)

    def generate_text(self, prompt, system="", max_tokens=800):
        self.calls += 1
        return self.payload

    def describe(self):
        return {"id": self.id,
                "capabilities": [str(c) for c in self.capabilities],
                "available": True, "detail": "fake planner ok"}


_MODEL_GRAPH = json.dumps({"tasks": [
    {"key": "script", "agent": "script", "name": "Model script",
     "depends_on": [], "params": {}},
    {"key": "character", "agent": "character", "name": "Model character",
     "depends_on": [], "params": {}},
    {"key": "video", "agent": "video", "name": "Model video",
     "depends_on": ["script"], "params": {}},
    {"key": "animation", "agent": "animation", "name": "Model animation",
     "depends_on": ["video", "character"], "params": {}},
    {"key": "quality", "agent": "quality", "name": "Model quality",
     "depends_on": ["animation"], "params": {}},
    {"key": "publish", "agent": "publish", "name": "Model publish",
     "depends_on": ["animation", "quality"], "params": {},
     "requires_approval": True},
]})


class TestModelPlanEngages(_EnvScrubTestCase):
    """--use-model planning must reach a real model provider.

    Regression: _model_plan selected the "structured" capability,
    whose routing returns the offline template provider first, so
    model planning silently never engaged unless provider.structured
    was explicitly configured.
    """

    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.studio = ZeroStudio.open(Path(self.tmp.name))
        # Isolate from any ambient local Ollama server (see offline
        # acceptance test): the fake provider must be the only model.
        ollama = self.studio.providers.get("ollama")
        if ollama is not None:
            ollama.base_url = "http://127.0.0.1:9"

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass
        self._restore_env()

    def test_model_graph_replaces_deterministic_when_provider_available(self):
        fake = _FakePlannerProvider(_MODEL_GRAPH)
        self.studio.providers.register(fake)
        _name, specs, meta = self.studio.orchestrator.plan(
            "A test request", kind="short", options={}, use_model=True)
        self.assertGreaterEqual(fake.calls, 1)
        self.assertEqual([s.key for s in specs],
                         ["script", "character", "video", "animation",
                          "quality", "publish"])
        self.assertEqual(specs[0].name, "Model script")
        self.assertEqual(meta["planner"], "model")

    def test_descriptive_keys_canonicalised_and_publish_gated(self):
        # Small models invent descriptive keys and forget the publish
        # approval flag; both are repaired deterministically (unique
        # agents only) instead of discarding an otherwise sound graph.
        payload = json.dumps({"tasks": [
            {"key": "opening", "agent": "script", "name": "Opening",
             "depends_on": [], "params": {}},
            {"key": "cast", "agent": "character", "name": "Cast",
             "depends_on": [], "params": {}},
            {"key": "clip", "agent": "video", "name": "Clip",
             "depends_on": ["opening"], "params": {}},
            {"key": "anim", "agent": "animation", "name": "Anim",
             "depends_on": ["clip", "cast"], "params": {}},
            {"key": "qc", "agent": "quality", "name": "QC",
             "depends_on": ["anim"], "params": {}},
            {"key": "ship", "agent": "publish", "name": "Ship",
             "depends_on": ["anim", "qc"], "params": {}},
        ]})
        fake = _FakePlannerProvider(payload)
        self.studio.providers.register(fake)
        _name, specs, meta = self.studio.orchestrator.plan(
            "A test request", kind="short", options={}, use_model=True)
        self.assertEqual(meta["planner"], "model")
        self.assertEqual([s.key for s in specs],
                         ["script", "character", "video", "animation",
                          "quality", "publish"])
        self.assertEqual(specs[2].depends_on, ("script",))
        self.assertEqual(specs[3].depends_on, ("video", "character"))
        self.assertEqual(specs[5].name, "Ship")
        self.assertTrue(specs[5].requires_approval)

    def test_garbage_model_output_falls_back_to_deterministic(self):
        fake = _FakePlannerProvider("not json at all")
        self.studio.providers.register(fake)
        _name, specs, meta = self.studio.orchestrator.plan(
            "A test request", kind="short", options={}, use_model=True)
        self.assertGreaterEqual(fake.calls, 1)
        self.assertEqual(meta["planner"], "deterministic")
        self.assertIn("timeline", [s.key for s in specs])
        self.assertNotIn("Model script", [s.name for s in specs])

    def test_no_model_still_deterministic(self):
        _name, specs, _meta = self.studio.orchestrator.plan(
            "A test request", kind="short", options={}, use_model=True)
        self.assertIn("timeline", [s.key for s in specs])

    def test_invalid_model_graphs_fall_back(self):
        def graph(*tasks):
            return json.dumps({"tasks": list(tasks)})

        def task(key, agent, deps=(), approval=False):
            return {"key": key, "agent": agent, "name": key,
                    "depends_on": list(deps), "params": {},
                    "requires_approval": approval}

        cases = {
            "cycle": graph(task("script", "script", ["music"]),
                            task("music", "music", ["script"])),
            "dangling_dep": graph(task("script", "script", ["missing_task"])),
            "duplicate_keys": graph(task("script", "script"),
                                    task("script", "music")),
            "publish_without_quality": graph(
                task("script", "script"),
                task("character", "character"),
                task("video", "video", ["script"]),
                task("animation", "animation", ["video", "character"]),
                task("publish", "publish", ["animation"], approval=True)),
            "duplicate_agents_descriptive_keys": graph(
                task("clip_one", "video"),
                task("clip_two", "video"),
                task("cast", "character"),
                task("anim", "animation", ["clip_one"]),
                task("qc", "quality", ["anim"]),
                task("ship", "publish", ["anim", "qc"], approval=True)),
        }
        for name, payload in cases.items():
            with self.subTest(case=name):
                fake = _FakePlannerProvider(payload)
                self.studio.providers.register(fake)
                _name, specs, _meta = self.studio.orchestrator.plan(
                    "A test request", kind="short", options={}, use_model=True)
                self.assertGreaterEqual(fake.calls, 1)
                self.assertIn("timeline", [s.key for s in specs], name)


class _FakeProducer(Agent):
    name = "fake-producer"
    title = "Fake Producer"

    def run(self, msg: TaskMessage, ctx) -> AgentResult:
        return AgentResult(output={"greeting": "TOPSECRET-MARKER", "value": 3},
                           summary="made it")


class _FakeConsumer(Agent):
    name = "fake-consumer"
    title = "Fake Consumer"

    def __init__(self):
        self.seen_upstream: dict = {}

    def run(self, msg: TaskMessage, ctx) -> AgentResult:
        self.seen_upstream = {k: dict(v) for k, v in msg.upstream.items()}
        return AgentResult(output={"seen": sorted(msg.upstream)}, summary="used it")


class TestEngineContractsAndHandoff(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.studio = ZeroStudio.open(Path(self.tmp.name))
        self.project = self.studio.create_project("Phase5 Engine Test")
        self.consumer = _FakeConsumer()
        self.engine = WorkflowEngine(
            self.studio.db,
            {"fake-producer": _FakeProducer(), "fake-consumer": self.consumer},
            self.studio.config, self.studio.studios, self.studio.providers,
            self.studio.projects, self.studio.assets,
        )

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass
        self._restore_env()

    def _create_fake_chain(self) -> str:
        specs = [
            _spec("make", "fake-producer"),
            _spec("use", "fake-consumer", ("make",)),
        ]
        return self.engine.create(
            self.project["id"], "chain", "request", specs)

    def test_create_rejects_known_agent_contract_violation(self):
        with self.assertRaises(ValidationError) as ctx:
            self.engine.create(
                self.project["id"], "bad", "request",
                [_spec("anim", "animation")])
        self.assertIn("contract", str(ctx.exception))

    def test_handoff_event_records_keys_not_values(self):
        wid = self._create_fake_chain()
        self.engine.run(wid, timeout=30)
        tasks = self.engine.tasks(wid)
        self.assertEqual({str(t.status) for t in tasks}, {str(TaskStatus.COMPLETED)})

        rows = self.studio.db.query(
            "SELECT payload FROM events WHERE workflow_id = ? "
            "AND kind = 'agent.handoff' ORDER BY id", (wid,))
        self.assertEqual(len(rows), 2)
        payloads = [json.loads(r["payload"]) for r in rows]
        producer = [p for p in payloads if p["key"] == "make"][0]
        self.assertEqual(producer["agent"], "fake-producer")
        self.assertEqual(producer["provides"], ["greeting", "value"])
        self.assertEqual(producer["consumers"], ["use"])
        # The whole point of keys-only: content must not reach the event log.
        for row in rows:
            self.assertNotIn("TOPSECRET-MARKER", row["payload"])
        consumer = [p for p in payloads if p["key"] == "use"][0]
        self.assertEqual(consumer["consumers"], [])
        self.assertEqual(consumer["provides"], ["seen"])

        # The consumer actually received the producer's upstream output.
        self.assertEqual(self.consumer.seen_upstream.get("make", {}).get("value"), 3)

    def test_engine_trace_declared_vs_observed(self):
        wid = self._create_fake_chain()
        self.engine.run(wid, timeout=30)
        trace = self.engine.trace(wid)
        self.assertEqual(trace["workflow_id"], wid)
        steps = {s["key"]: s for s in trace["steps"]}
        self.assertEqual(sorted(steps), ["make", "use"])
        self.assertEqual(steps["make"]["observed_provides"], ["greeting", "value"])
        self.assertIsNone(steps["make"]["declared_provides"])  # fake: no contract
        self.assertEqual(steps["make"]["consumers"], ["use"])
        self.assertEqual(steps["use"]["depends_on"], ["make"])
        self.assertIn("ompleted", steps["make"]["status"])

    def test_trace_unknown_workflow_raises(self):
        with self.assertRaises(NotFound):
            self.engine.trace("wfl_missing")


class TestStudioWebCliTrace(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase5 Trace Test")
        self.wid = self.studio.submit(
            self.project["id"], "a test bed", kind="music", start=False)

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass
        self._restore_env()

    def test_studio_trace_declared_provides(self):
        trace = self.studio.orchestration_trace(self.wid)
        self.assertEqual(trace["workflow_id"], self.wid)
        self.assertEqual(len(trace["steps"]), 1)
        step = trace["steps"][0]
        self.assertEqual(step["agent"], "music")
        self.assertIn("path", step["declared_provides"])
        self.assertEqual(step["observed_provides"], [])  # not run yet
        self.assertEqual(step["consumers"], [])

    def test_web_trace_endpoint(self):
        client = create_app(self.studio, api_token="").test_client()
        ok = client.get(f"/api/workflows/{self.wid}/trace")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.get_json()["workflow_id"], self.wid)
        missing = client.get("/api/workflows/wfl_missing/trace")
        self.assertEqual(missing.status_code, 404)

    def test_cli_trace_command(self):
        self.studio.close()
        out = io.StringIO()
        with mock.patch("zero.cli._open",
                        side_effect=lambda: ZeroStudio.open(self.root_path)), \
                contextlib.redirect_stdout(out):
            code = cli_main(["trace", self.wid])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn(self.wid, text)
        self.assertIn('"declared_provides"', text)
        self.studio = ZeroStudio.open(self.root_path)


if __name__ == "__main__":
    unittest.main()
