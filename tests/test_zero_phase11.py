"""Phase 11 regression tests: Learning Intelligence coverage analysis.

Covers preview document shape (mirrors EducationStudio.lesson without
writing), placeholder/fact/source/quiz/caption coverage rules, saved-lesson
analysis via Education Studio, and CLI/web surfaces. Nothing is invented:
empty points must analysis-fail.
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

from zero.app import ZeroStudio
from zero.cli import main as cli_main
from zero.errors import NotFound, ValidationError
from zero.learning import LearningIntelligence
from zero.web import create_app

_DATA_DIR_VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
                  "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")

POINTS = ["Water boils at 100C at sea level.", "Steam rises when heated."]
SOURCES = ["https://example.org/physics"]
QUIZ = [{"question": "At what temperature does water boil at sea level?",
         "answer": "100C"}]


class _EnvScrubTestCase(unittest.TestCase):
    def _scrub_env(self) -> None:
        self._saved_env = {k: os.environ.pop(k) for k in _DATA_DIR_VARS if k in os.environ}

    def _restore_env(self) -> None:
        os.environ.update(getattr(self, "_saved_env", {}))


class TestLearningPreview(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase11 Learning Test")
        self.pid = self.project["id"]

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

    def test_preview_ready_with_facts_sources_quiz(self):
        report = self.studio.learning_preview(
            "Boiling water", points=POINTS, sources=SOURCES, quiz=QUIZ)
        analysis = report["analysis"]
        self.assertTrue(analysis["ready"], analysis)
        self.assertEqual(analysis["coverage"]["fact_scenes"], 2)
        self.assertEqual(analysis["coverage"]["placeholder_scenes"], [])
        self.assertEqual(analysis["coverage"]["facts_supplied_by_user"], 2)
        self.assertEqual(analysis["coverage"]["sources_linked"], 1)
        self.assertEqual(analysis["coverage"]["quiz_questions"], 1)
        self.assertEqual(len(report["document"]["scenes"]), 3)
        # Preview writes nothing.
        lesson_path = Path(self.project["root"]) / "lesson.json"
        self.assertFalse(lesson_path.exists())

    def test_preview_without_points_is_not_ready(self):
        report = self.studio.learning_preview("Empty topic")
        analysis = report["analysis"]
        self.assertFalse(analysis["ready"])
        self.assertEqual(analysis["coverage"]["placeholder_scenes"], [2])
        self.assertTrue(any("no user-supplied facts" in p
                            for p in analysis["problems"]))

    def test_missing_sources_and_quiz_warn_only(self):
        report = self.studio.learning_preview("Topic", points=POINTS)
        analysis = report["analysis"]
        self.assertTrue(analysis["ready"])
        self.assertTrue(any("no sources" in w for w in analysis["warnings"]))
        self.assertTrue(any("comprehension" in w for w in analysis["warnings"]))

    def test_validation(self):
        with self.assertRaises(ValidationError):
            self.studio.learning_preview("   ")
        with self.assertRaises(ValidationError):
            self.studio.learning_preview("x", scene_seconds="slow")

    def test_preview_matches_studio_lesson_shape(self):
        preview = self.studio.learning_preview(
            "Topic", points=POINTS, sources=SOURCES, scene_seconds=8.0)["document"]
        written = self.studio.studios.get("education").lesson(
            self.pid, "Topic", points=POINTS, sources=SOURCES, scene_seconds=8.0)
        self.assertEqual(preview["scenes"], written["scenes"])
        self.assertEqual(preview["total_duration"], written["total_duration"])


class TestLearningAnalysis(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase11 Analysis Test")
        self.pid = self.project["id"]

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

    def test_saved_lesson_analysis(self):
        self.studio.studios.get("education").lesson(
            self.pid, "Topic", points=POINTS, sources=SOURCES, quiz=QUIZ)
        report = self.studio.learning_analysis(self.pid)
        self.assertTrue(report["ready"], report)
        self.assertEqual(report["project_id"], self.pid)
        self.assertEqual(report["coverage"]["caption_count"], 3)

    def test_saved_placeholder_lesson_not_ready(self):
        self.studio.studios.get("education").lesson(self.pid, "Topic")
        report = self.studio.learning_analysis(self.pid)
        self.assertFalse(report["ready"])

    def test_missing_lesson_and_project(self):
        with self.assertRaises(NotFound):
            self.studio.learning_analysis(self.pid)
        with self.assertRaises(NotFound):
            self.studio.learning_analysis("prj_missing")

    def test_class_directly(self):
        intel = LearningIntelligence(self.studio)
        doc = {"topic": "T", "scenes": [], "sources": [], "quiz": [],
               "verification": {"facts_supplied_by_user": 0}}
        result = intel.analyze_document(doc)
        self.assertFalse(result["ready"])
        self.assertEqual(result["coverage"]["scene_count"], 0)


class TestWebAndCliLearning(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        self.project = self.studio.create_project("Phase11 Web/Cli Test")
        self.pid = self.project["id"]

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

    def test_web_endpoints(self):
        client = create_app(self.studio, api_token="").test_client()
        ok = client.post("/api/learning/preview", json={
            "topic": "Boiling", "points": POINTS, "sources": SOURCES})
        self.assertEqual(ok.status_code, 200)
        self.assertTrue(ok.get_json()["analysis"]["ready"])
        self.assertEqual(client.post("/api/learning/preview", json={
            "topic": "x", "points": "nope"}).status_code, 400)
        self.assertEqual(client.post("/api/learning/preview", json={
            "topic": "x", "scene_seconds": "slow"}).status_code, 400)
        self.assertEqual(client.get(
            "/api/projects/prj_missing/learning").status_code, 404)

        self.studio.studios.get("education").lesson(
            self.pid, "Topic", points=POINTS, sources=SOURCES)
        saved = client.get(f"/api/projects/{self.pid}/learning")
        self.assertEqual(saved.status_code, 200)
        self.assertTrue(saved.get_json()["ready"])

    def _run_main(self, argv):
        out = io.StringIO()
        with mock.patch("zero.cli._open",
                        side_effect=lambda: ZeroStudio.open(self.root_path)), \
                contextlib.redirect_stdout(out):
            code = cli_main(argv)
        return code, out.getvalue()

    def test_cli_learning_commands(self):
        self.studio.studios.get("education").lesson(
            self.pid, "Topic", points=POINTS, sources=SOURCES)
        self.studio.close()
        code, out = self._run_main(["learning-analyze", self.pid])
        self.assertEqual(code, 0)
        self.assertIn('"ready": true', out)

        code, out = self._run_main(
            ["learning-preview", "Empty"])
        self.assertEqual(code, 1)
        self.assertIn('"ready": false', out)

        code, out = self._run_main([
            "learning-preview", "Boiling",
            "--points", json.dumps(POINTS),
            "--sources", json.dumps(SOURCES)])
        self.assertEqual(code, 0)
        self.assertIn('"ready": true', out)
        self.studio = ZeroStudio.open(self.root_path)


if __name__ == "__main__":
    unittest.main()
