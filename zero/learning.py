"""Learning Intelligence (Phase 11).

Structure-only analysis for lessons. Education Studio already treats
lessons as user-supplied facts plus ZERO-supplied structure; this layer
makes that auditable: it previews a lesson document (same scene shape as
``EducationStudio.lesson`` but without writing it) and analyses coverage —
user-supplied fact scenes vs placeholders, sources, quiz, caption coverage,
scene pacing — and reports problems and warnings. It invents nothing: no
facts, statistics, citations, or quiz questions are generated here.
"""

from __future__ import annotations

from typing import Any

from .errors import ValidationError
from .studios.education_studio import EducationStudio


def _is_placeholder(text: Any) -> bool:
    return "[add" in str(text or "").lower()


def _scene_words(scene: dict[str, Any]) -> int:
    return len(str(scene.get("narration") or "").split())


class LearningIntelligence:
    """Lesson preview/analysis on top of a ZeroStudio (or EducationStudio)."""

    def __init__(self, studio: Any) -> None:
        self.studio = studio

    # ------------------------------------------------------------------ preview
    def preview(
        self,
        topic: str,
        *,
        points: list[str] | None = None,
        sources: list[str] | None = None,
        quiz: list[dict[str, Any]] | None = None,
        scene_seconds: float = 8.0,
    ) -> dict[str, Any]:
        """Build the lesson document in memory (no write) and analyse it."""
        if not str(topic or "").strip():
            raise ValidationError("a lesson topic is required")
        supplied = [str(p).strip() for p in (points or []) if str(p or "").strip()]
        if isinstance(scene_seconds, bool) or not isinstance(scene_seconds, (int, float)):
            raise ValidationError("scene_seconds must be a number")
        scene_seconds = max(2.0, min(60.0, float(scene_seconds)))
        scenes = [{
            "index": 1,
            "title": topic,
            "narration": f"Lesson: {topic}",
            "duration": round(min(scene_seconds, 5.0), 2),
            "captions": [{"start": 0.0, "end": 3.0, "text": topic}],
        }]
        for index, point in enumerate(supplied, start=2):
            scenes.append({
                "index": index,
                "title": f"Point {index - 1}",
                "narration": point,
                "duration": scene_seconds,
                "captions": [{"start": 0.0, "end": min(3.5, scene_seconds), "text": point}],
            })
        if not supplied:
            scenes.append({
                "index": 2,
                "title": "Content",
                "narration": "[add the lesson content you can verify]",
                "duration": scene_seconds,
                "captions": [{"start": 0.0, "end": 3.0, "text": "[add content]"}],
            })
        document = {
            "topic": topic,
            "scenes": scenes,
            "total_duration": round(sum(s["duration"] for s in scenes), 2),
            "sources": list(sources or []),
            "quiz": list(quiz or []),
            "verification": {
                "facts_supplied_by_user": len(supplied),
                "sources_linked": len(sources or []),
                "note": (
                    "ZERO did not add facts, statistics or citations. Add sources for every "
                    "claim before publishing."
                ),
            },
        }
        return {"document": document, "analysis": self.analyze_document(document)}

    # ------------------------------------------------------------------ analysis
    def analyze_project(self, project_id: str) -> dict[str, Any]:
        document = self.studio.projects.read_json(project_id, "lesson.json")
        result = self.analyze_document(document)
        result["project_id"] = project_id
        return result

    def analyze_document(self, document: dict[str, Any]) -> dict[str, Any]:
        scenes = list(document.get("scenes") or [])
        sources = list(document.get("sources") or [])
        quiz = list(document.get("quiz") or [])
        verification = document.get("verification") or {}
        problems: list[str] = []
        warnings: list[str] = []

        placeholder_indexes: list[int] = []
        fact_scenes = 0
        caption_scenes = 0
        narrations: list[str] = []
        for scene in scenes:
            index = int(scene.get("index") or 0)
            narration = str(scene.get("narration") or "")
            narrations.append(narration.strip().lower())
            captions = scene.get("captions") or []
            if captions:
                caption_scenes += 1
            if _is_placeholder(narration) or any(
                    _is_placeholder(c.get("text")) for c in captions):
                placeholder_indexes.append(index)
            elif index > 1 or verification.get("facts_supplied_by_user"):
                if index > 1:
                    fact_scenes += 1
            duration = float(scene.get("duration") or 0.0)
            if duration < 2.0:
                warnings.append(f"scene {index} is very short ({duration:g}s)")
            elif duration > 30.0:
                warnings.append(f"scene {index} is long ({duration:g}s); consider trimming")

        supplied = int(verification.get("facts_supplied_by_user") or 0)
        if supplied == 0 and placeholder_indexes:
            problems.append(
                "lesson has no user-supplied facts (placeholder scene(s) "
                f"{placeholder_indexes}); add verified points")
        elif supplied == 0:
            problems.append("lesson has no user-supplied facts; add verified points")
        for index in placeholder_indexes:
            if supplied:
                problems.append(f"scene {index} still contains a placeholder")
        if not sources:
            warnings.append("no sources linked; add a source for every claim before publishing")
        if not quiz:
            warnings.append("no comprehension check supplied")
        if scenes and caption_scenes < len(scenes):
            warnings.append(
                f"{len(scenes) - caption_scenes} scene(s) have no captions")
        seen: set[str] = set()
        for text in narrations:
            if text and text in seen:
                warnings.append("duplicate narration across scenes")
                break
            seen.add(text)

        total = float(document.get("total_duration")
                      or sum(float(s.get("duration") or 0.0) for s in scenes))
        captions = EducationStudio.captions(document)
        return {
            "topic": document.get("topic"),
            "ready": not problems,
            "problems": problems,
            "warnings": warnings,
            "coverage": {
                "scene_count": len(scenes),
                "fact_scenes": fact_scenes,
                "placeholder_scenes": placeholder_indexes,
                "facts_supplied_by_user": supplied,
                "sources_linked": len(sources),
                "quiz_questions": len(quiz),
                "caption_scenes": caption_scenes,
                "caption_count": len(captions),
                "total_duration_seconds": round(total, 3),
                "avg_scene_seconds": round(total / len(scenes), 3) if scenes else 0.0,
                "avg_words_per_scene": round(
                    sum(_scene_words(s) for s in scenes) / len(scenes), 1) if scenes else 0.0,
            },
            "verification_note": verification.get("note"),
        }
