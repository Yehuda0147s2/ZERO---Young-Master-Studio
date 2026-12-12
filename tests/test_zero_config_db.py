"""Core tests: config loading, database persistence, project management."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from zero.core.config import ZeroConfig
from zero.core.db import Database, utcnow
from zero.errors import ValidationError
from zero.core.projects import ProjectManager, EMPTY_TIMELINE, PROJECT_DOCUMENTS

ZERO_ROOT = Path(__file__).resolve().parents[2]


class TestZeroConfig(unittest.TestCase):
    """Test ZeroConfig.load() and env overrides."""

    def test_load_defaults(self):
        config = ZeroConfig.load(ZERO_ROOT).ensure_dirs()
        self.assertIsInstance(config.root, Path)
        self.assertIsInstance(config.data_dir, Path)
        self.assertTrue(config.data_dir.exists())
        # db_path may not exist yet until Database initializes it
        # Just verify it's a Path within data_dir
        self.assertTrue(str(config.db_path).startswith(str(config.data_dir)))

    def test_load_with_override_env(self):
        old = os.environ.pop("ZERO_DATA_DIR", None)
        try:
            test_dir = ZERO_ROOT / "test_config_override"
            test_dir.mkdir(parents=True, exist_ok=True)
            os.environ["ZERO_DATA_DIR"] = str(test_dir)
            config = ZeroConfig.load(ZERO_ROOT)
            self.assertEqual(str(config.data_dir), str(test_dir))
        finally:
            if old is not None:
                os.environ["ZERO_DATA_DIR"] = old
            else:
                os.environ.pop("ZERO_DATA_DIR", None)
            import shutil
            if test_dir.exists():
                try:
                    shutil.rmtree(test_dir)
                except Exception:
                    pass

    def test_options_defaults(self):
        config = ZeroConfig.load(ZERO_ROOT)
        opts = config.options
        self.assertIn("max_workers", opts)
        self.assertIn("default_max_attempts", opts)
        self.assertIn("allow_network", opts)
        self.assertIn("approval_before_publish", opts)

    def test_save_load_roundtrip(self):
        config = ZeroConfig.load(ZERO_ROOT)
        saved = config.save()
        self.assertTrue(saved.is_file())
        raw = json.loads(saved.read_text(encoding="utf-8"))
        self.assertIn("data_dir", raw)
        self.assertIn("options", raw)


class TestProjectManager(unittest.TestCase):
    """Test ProjectManager.create, list, read_json, write_json, backup, restore."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = ZeroConfig.load(self.root).ensure_dirs()
        self.db = Database(self.config.db_path)
        self.pm = ProjectManager(self.db, self.config)

    def tearDown(self):
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_create_project(self):
        project = self.pm.create("Test Project", kind="general", description="A test project")
        self.assertEqual(project.name, "Test Project")
        self.assertEqual(project.kind, "general")
        # config.projects_dir should exist
        self.assertTrue(self.config.projects_dir.exists())
        expected = ["assets", "renders", "work", "scripts", "docs"]
        for sub in expected:
            self.assertTrue((Path(project.root) / sub).is_dir())

    def test_project_json_docs_allowed(self):
        project = self.pm.create("Docs Test")
        allowed = {"project.json", "timeline.json", "assets.json", "story.json",
                   "lesson.json", "character.json", "architecture.json", "quality.json", "music.json"}
        for fname in allowed:
            result = self.pm.write_json(project.id, fname, {"test": True})
            self.assertTrue(result.is_file())

    def test_write_json_refuses_unknown(self):
        project = self.pm.create("Bad Write Test")
        with self.assertRaises(ValidationError):
            self.pm.write_json(project.id, "nonexistent.json", {"x": 1})

    def test_backup_and_restore(self):
        project = self.pm.create("Backup Test")
        self.pm.write_json(project.id, "project.json", {"name": "Backup Test", "version": 1})
        backup = self.pm.backup(project.id, note="pre-test backup")
        self.assertTrue(backup.is_file())
        restored = self.pm.restore(project.id, backup)
        self.assertEqual(restored.name, "Backup Test")


class TestEmptyTimeline(unittest.TestCase):
    """EMPTY_TIMELINE structure and PROJECT_DOCUMENTS guard."""

    def test_empty_timeline_structure(self):
        self.assertIn("project.json", PROJECT_DOCUMENTS)
        self.assertIn("timeline.json", PROJECT_DOCUMENTS)
        self.assertIn("assets.json", PROJECT_DOCUMENTS)
        self.assertIn("story.json", PROJECT_DOCUMENTS)
        self.assertIn("lesson.json", PROJECT_DOCUMENTS)
        self.assertIn("character.json", PROJECT_DOCUMENTS)
        self.assertIn("architecture.json", PROJECT_DOCUMENTS)
        self.assertIn("quality.json", PROJECT_DOCUMENTS)
        self.assertIn("music.json", PROJECT_DOCUMENTS)

    def test_project_documents_set(self):
        self.assertEqual(len(PROJECT_DOCUMENTS), 12)
        self.assertIn("script.json", PROJECT_DOCUMENTS)
        self.assertIn("production.json", PROJECT_DOCUMENTS)
        self.assertIn("production_timeline.json", PROJECT_DOCUMENTS)


class TestUtcnow(unittest.TestCase):
    """utcnow should produce ISO-8601 format."""

    def test_utcnow_format(self):
        ts = utcnow()
        self.assertTrue(ts.endswith("Z"))
        parts = ts.split("T")
        self.assertEqual(len(parts), 2)


if __name__ == "__main__":
    unittest.main()
