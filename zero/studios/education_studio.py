"""Education Studio — lessons that are structure, not invented facts."""

from __future__ import annotations

from typing import Any

from ..errors import AgentError
from .base import Studio


class EducationStudio(Studio):
    def __init__(self, projects: Any) -> None:
        super().__init__(
            id="education",
            title="Education Studio",
            description="Builds lesson scenes, caption timings and a comprehension check.",
            capabilities=("lesson_plan", "scene_captions", "quiz"),
            tools=("json", "template planner"),
            notes="You supply the facts; ZERO supplies the structure and timings.",
        )
        self.projects = projects

    def lesson(
        self,
        project_id: str,
        topic: str,
        *,
        points: list[str] | None = None,
        scene_seconds: float = 8.0,
        sources: list[str] | None = None,
        quiz: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if not topic.strip():
            raise AgentError("a lesson topic is required")
        supplied = [str(p).strip() for p in (points or []) if str(p).strip()]
        scene_seconds = max(2.0, min(60.0, float(scene_seconds)))

        scenes = [
            {
                "index": 1,
                "title": topic,
                "narration": f"Lesson: {topic}",
                "duration": round(min(scene_seconds, 5.0), 2),
                "captions": [{"start": 0.0, "end": 3.0, "text": topic}],
            }
        ]
        for index, point in enumerate(supplied, start=2):
            scenes.append(
                {
                    "index": index,
                    "title": f"Point {index - 1}",
                    "narration": point,
                    "duration": scene_seconds,
                    "captions": [{"start": 0.0, "end": min(3.5, scene_seconds), "text": point}],
                }
            )
        if not supplied:
            scenes.append(
                {
                    "index": 2,
                    "title": "Content",
                    "narration": "[add the lesson content you can verify]",
                    "duration": scene_seconds,
                    "captions": [{"start": 0.0, "end": 3.0, "text": "[add content]"}],
                }
            )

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
        self.projects.write_json(project_id, "lesson.json", document)
        return document

    @staticmethod
    def captions(document: dict[str, Any]) -> list[tuple[float, float, str]]:
        """Flatten lesson captions into absolute timings for the renderer."""
        output: list[tuple[float, float, str]] = []
        offset = 0.0
        for scene in document.get("scenes") or []:
            for caption in scene.get("captions") or []:
                start = offset + float(caption.get("start") or 0.0)
                end = offset + float(caption.get("end") or 0.0)
                if end > start and str(caption.get("text") or "").strip():
                    output.append((round(start, 3), round(end, 3), str(caption["text"])))
            offset += float(scene.get("duration") or 0.0)
        return output
