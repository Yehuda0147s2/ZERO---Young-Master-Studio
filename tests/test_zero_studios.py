"""Studio smoke tests + agent registry + orchestrator plan shapes."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from zero.core.config import ZeroConfig
from zero.core.db import Database
from zero.core.projects import ProjectManager
from zero.core.assets import AssetLibrary
from zero.errors import AgentError, ValidationError
from zero.orchestrator import ZeroOrchestrator, AGENT_NAMES
from zero.providers import ZeroModelManager
from zero.studios import build_registry


def make_env(tmp: Path):
    config = ZeroConfig.load(tmp).ensure_dirs()
    db = Database(config.db_path)
    pm = ProjectManager(db, config)
    assets = AssetLibrary(db, pm)
    providers = ZeroModelManager(config)
    studios = build_registry(projects=pm, assets=assets, config=config, providers=providers)
    return config, db, pm, assets, providers, studios


class TestStudioRegistry(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config, self.db, self.pm, self.assets, self.providers, self.studios = make_env(
            Path(self.tmp.name))

    def tearDown(self):
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_thirteen_studios(self):
        self.assertEqual(len(self.studios), 13)
        ids = {s.id for s in self.studios.all()}
        self.assertEqual(ids, {"assets", "timeline", "story", "character", "animation",
                               "video", "music", "education", "architecture",
                               "thumbnail", "subtitle", "publish", "quality"})

    def test_describe_all_truthful(self):
        for d in self.studios.describe_all():
            self.assertIn("id", d)
            self.assertIn("available", d)
            self.assertIn("capabilities", d)

    def test_missing_studio_raises(self):
        from zero.errors import NotFound
        with self.assertRaises(NotFound):
            self.studios.get("nope")

    def test_asset_studio_import_and_verify(self):
        project = self.pm.create("Assets Test")
        # Create a small text file as a fake "asset"
        src = Path(self.tmp.name) / "note.txt"
        src.write_text("hello zero", encoding="utf-8")
        studio = self.studios.get("assets")
        record = studio.import_media(project.id, str(src))
        self.assertEqual(record["sha256"] is not None, True)
        result = studio.verify(project.id)
        self.assertTrue(result["ok"])

    def test_story_offline_template(self):
        project = self.pm.create("Story Test")
        studio = self.studios.get("story")
        story = studio.outline(project.id, "Teach me about gravity", use_model=False)
        self.assertEqual(story["provider"], "offline-template")
        self.assertGreater(len(story["scenes"]), 0)

    def test_education_no_invented_facts(self):
        project = self.pm.create("Edu Test")
        studio = self.studios.get("education")
        lesson = studio.lesson(project.id, "Fractions", points=["A fraction is a part of a whole."],
                               sources=["https://example.org/fractions"])
        self.assertEqual(lesson["verification"]["facts_supplied_by_user"], 1)
        self.assertEqual(lesson["verification"]["sources_linked"], 1)
        caps = studio.captions(lesson)
        self.assertGreater(len(caps), 0)

    def test_publish_draft_requires_rights(self):
        project = self.pm.create("Pub Test")
        # Create a dummy video file
        video = Path(self.tmp.name) / "dummy.mp4"
        video.write_bytes(b"fake")
        studio = self.studios.get("publish")
        with self.assertRaises(ValidationError):
            studio.draft(project.id, title="T", video=str(video), rights="bogus")
        draft = studio.draft(project.id, title="My Short", video=str(video), rights="owned",
                             description="desc", hashtags=["Zero"])
        self.assertEqual(draft["status"], "draft")
        self.assertFalse(draft["auto_publish"])
        self.assertTrue(draft["requires_human_approval"])


class TestOrchestrator(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config, self.db, self.pm, self.assets, self.providers, self.studios = make_env(
            Path(self.tmp.name))
        self.orch = ZeroOrchestrator(self.providers)

    def tearDown(self):
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_short_plan_shape(self):
        name, specs, meta = self.orch.plan("A short about the sea", kind="short")
        keys = [s.key for s in specs]
        self.assertIn("script", keys)
        self.assertIn("timeline", keys)
        self.assertIn("character", keys)
        self.assertIn("video", keys)
        self.assertIn("animation", keys)
        self.assertIn("quality", keys)
        self.assertIn("publish", keys)
        agents = {s.agent for s in specs}
        self.assertTrue(agents <= AGENT_NAMES)

    def test_education_plan_shape(self):
        name, specs, meta = self.orch.plan("Lesson on tides", kind="education",
                                           options={"points": ["Tides are caused by gravity."]})
        keys = [s.key for s in specs]
        self.assertIn("education", keys)
        self.assertNotIn("script", keys)

    def test_music_plan(self):
        name, specs, meta = self.orch.plan("bed", kind="music")
        self.assertEqual(len(specs), 1)
        self.assertEqual(specs[0].agent, "music")

    def test_character_plan(self):
        name, specs, meta = self.orch.plan("hero", kind="character")
        self.assertEqual(len(specs), 1)
        self.assertEqual(specs[0].agent, "character")

    def test_architecture_plan(self):
        name, specs, meta = self.orch.plan("gallery", kind="architecture")
        agents = [s.agent for s in specs]
        self.assertIn("architecture", agents)
        self.assertIn("quality", agents)

    def test_unknown_kind_rejected(self):
        with self.assertRaises(ValidationError):
            self.orch.plan("x", kind="bogus")

    def test_custom_plan_validation(self):
        name, specs, meta = self.orch.plan("custom", kind="custom",
            options={"tasks": [{"key": "m", "agent": "music", "name": "M"}]})
        self.assertEqual(specs[0].agent, "music")
        with self.assertRaises(ValidationError):
            self.orch.plan("custom", kind="custom",
                options={"tasks": [{"key": "x", "agent": "nope", "name": "X"}]})

    def test_dependency_chain_valid(self):
        # All depends_on keys must exist within the plan
        for kind in ("short", "education", "architecture"):
            name, specs, meta = self.orch.plan("req", kind=kind)
            keys = {s.key for s in specs}
            for s in specs:
                for dep in s.depends_on:
                    self.assertIn(dep, keys, f"{kind}: {s.key} depends on missing {dep}")


class TestAgentRegistry(unittest.TestCase):
    def test_thirteen_agents(self):
        from zero.agents import build_agent_registry
        reg = build_agent_registry()
        self.assertEqual(len(reg), 13)
        for name, agent in reg.items():
            d = agent.describe()
            self.assertEqual(d["name"], name)


if __name__ == "__main__":
    unittest.main()
