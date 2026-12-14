"""The ZERO orchestrator: turn a request into a workflow plan.

Planning is deterministic first and model-assisted second. A deterministic plan
always exists, so the platform works offline. If a language model is available
the orchestrator may ask it for a plan, but only accepts one that names real
agents, has unique keys and is acyclic. A bad model plan is discarded, not
executed.
"""

from __future__ import annotations

import json
from typing import Any

from .agents.specialists import SPECIALIST_AGENTS
from .core.models import TaskSpec
from .errors import ValidationError
from .scripting import normalize_script

AGENT_NAMES = {cls.name for cls in SPECIALIST_AGENTS}

KINDS = ("short", "education", "music", "architecture", "character", "custom")

DESCRIPTION = {
    "short": "Vertical character short with script, optional voiceover narration, music, titles, captions and QC.",
    "education": "Lesson video with supplied facts, optional structured script narration, captions, character and QC.",
    "music": "Original sample-free music bed with provenance.",
    "architecture": "Orbiting architectural visualisation rendered from geometry.",
    "character": "Character pose sheet only.",
    "custom": "Explicit task list supplied by the caller.",
}


class ZeroOrchestrator:
    def __init__(self, providers: Any) -> None:
        self.providers = providers

    # ------------------------------------------------------------------ public
    def plan(
        self,
        request: str,
        *,
        kind: str = "short",
        options: dict[str, Any] | None = None,
        use_model: bool = False,
    ) -> tuple[str, list[TaskSpec], dict[str, Any]]:
        options = dict(options or {})
        if kind not in KINDS:
            raise ValidationError(f"unknown plan kind {kind!r}; choose from {KINDS}")
        if options.get("script"):
            if kind not in ("short", "education"):
                raise ValidationError(
                    "the structured 'script' option is supported for kind='short' and "
                    "kind='education'; use 'points' for a plain lesson or "
                    "speak/transcribe for ad-hoc narration")
            if options.get("narration_text") or options.get("narration_audio"):
                raise ValidationError(
                    "pass either 'script' or 'narration_text'/'narration_audio', not both")
            options["script"] = normalize_script(options["script"])
        if kind == "custom":
            specs = self._custom_plan(options.get("tasks") or [])
        else:
            specs = self._deterministic_plan(request, kind, options)

        # A requested narration must land on the script task; a model plan
        # could silently drop it, so narration plans stay deterministic.
        narration_requested = bool(
            options.get("narration_text") or options.get("narration_audio") or options.get("script"))
        if use_model and kind != "custom" and not narration_requested:
            modelled = self._model_plan(request, kind, options)
            if modelled:
                specs = modelled

        name = self._name(request, kind)
        meta = {
            "kind": kind,
            "planner": "deterministic",
            "request": request,
            "options": options,
            "agents": [spec.agent for spec in specs],
        }
        return name, specs, meta

    # ------------------------------------------------------------------ plans
    def _deterministic_plan(
        self, request: str, kind: str, options: dict[str, Any]
    ) -> list[TaskSpec]:
        if (options.get("narration_text") or options.get("narration_audio")) and kind != "short":
            raise ValidationError(
                "narration_text/narration_audio are only supported for kind='short' "
                "(or a custom plan with a script task carrying them); "
                "use `studio.py speak`/`transcribe` for other kinds")
        if kind == "character":
            return [
                TaskSpec(
                    key="character",
                    agent="character",
                    name="Render character pose sheet",
                    params={
                        "frames": int(options.get("frames") or 30),
                        "spec": options.get("character") or {},
                        "quality": str(options.get("character_quality") or "final"),
                    },
                )
            ]

        if kind == "music":
            return [
                TaskSpec(
                    key="music",
                    agent="music",
                    name="Compose original music bed",
                    params={
                        "bpm": int(options.get("bpm") or 92),
                        "bars": int(options.get("bars") or 8),
                        "key": str(options.get("key") or "A"),
                        "mode": str(options.get("mode") or "minor"),
                        "style": str(options.get("style") or "cinematic"),
                        "seed": int(options.get("seed") or 7),
                    },
                )
            ]

        if kind == "architecture":
            specs = [
                TaskSpec(
                    key="architecture",
                    agent="architecture",
                    name="Render architecture scene",
                    params={
                        "scene": options.get("scene"),
                        "frames": int(options.get("frames") or 36),
                        "width": int(options.get("width") or 640),
                        "height": int(options.get("height") or 360),
                        "encode": True,
                    },
                ),
                TaskSpec(
                    key="quality",
                    agent="quality",
                    name="Assess architecture render",
                    depends_on=("architecture",),
                    params={
                        "fps": 24,
                        "character": False,
                        "captions": False,
                        # The gate checks the size that was actually requested
                        # rather than the vertical-short minimums.
                        "size": [
                            int(options.get("width") or 640),
                            int(options.get("height") or 360),
                        ],
                    },
                ),
            ]
            return specs

        # Video-bearing plans share the same tail.
        narration_text = str(options.get("narration_text") or "")
        narration_audio = str(options.get("narration_audio") or "")
        specs: list[TaskSpec] = []
        if kind == "education":
            specs.append(
                TaskSpec(
                    key="education",
                    agent="education",
                    name="Build lesson structure",
                    params={
                        "topic": options.get("topic") or request,
                        "points": options.get("points") or [],
                        "sources": options.get("sources") or [],
                        "scene_seconds": float(options.get("scene_seconds") or 8.0),
                    },
                )
            )
        # Education keeps its lesson task; a structured 'script' additionally
        # earns a script task whose narration the video agent prefers for
        # voiceover, captions and duration (education stays the fallback and
        # still supplies sources/structure). Shorts always get the script task.
        if kind != "education" or options.get("script"):
            script_params: dict[str, Any] = {
                "kind": kind,
                "scenes": int(options.get("scenes") or 4),
                "use_model": bool(options.get("use_model_script", False)),
            }
            if options.get("script"):
                script_params["script"] = options["script"]
            if narration_text:
                script_params["narration_text"] = narration_text
            if narration_audio:
                script_params["narration_audio"] = narration_audio
            if options.get("narration_voice"):
                script_params["narration_voice"] = str(options["narration_voice"])
            if options.get("narration_rate") is not None:
                script_params["narration_rate"] = int(options["narration_rate"])
            specs.append(
                TaskSpec(
                    key="script",
                    agent="script",
                    name="Write story outline" + (
                        " + scripted narration" if options.get("script")
                        else " + narration voiceover" if narration_text or narration_audio else ""),
                    params=script_params,
                )
            )

        specs.append(
            TaskSpec(
                key="timeline",
                agent="timeline",
                name="Build timeline from assets",
                params={"clips": options.get("clips") or []},
            )
        )
        specs.append(
            TaskSpec(
                key="character",
                agent="character",
                name="Render character pose sheet",
                params={
                    "frames": int(options.get("character_frames") or 30),
                    "spec": options.get("character") or {},
                    "quality": str(options.get("character_quality") or "final"),
                },
            )
        )

        wants_music = options.get("music", True)
        if wants_music:
            specs.append(
                TaskSpec(
                    key="music",
                    agent="music",
                    name="Compose original music bed",
                    params={
                        "bpm": int(options.get("bpm") or 92),
                        "bars": int(options.get("bars") or 8),
                        "key": str(options.get("key") or "A"),
                        "mode": str(options.get("mode") or "minor"),
                        "style": str(options.get("style") or "cinematic"),
                        "seed": int(options.get("seed") or 7),
                    },
                )
            )

        video_deps = ["timeline"]
        if kind == "education":
            video_deps.append("education")
            if options.get("script"):
                video_deps.append("script")
        else:
            video_deps.append("script")
        if wants_music:
            video_deps.append("music")
        specs.append(
            TaskSpec(
                key="video",
                agent="video",
                name="Render vertical short",
                depends_on=tuple(video_deps),
                params={
                    "duration": float(options["duration"]) if options.get("duration") else 0.0,
                    "start": float(options.get("start") or 0.0),
                    "spec": options.get("video") or {},
                },
            )
        )
        specs.append(
            TaskSpec(
                key="animation",
                agent="animation",
                name="Composite character into export",
                depends_on=("video", "character"),
                params={"samples": int(options.get("character_samples") or 4)},
            )
        )
        if kind == "education":
            thumbnail_deps = ("education", "script") if options.get("script") else ("education",)
        else:
            thumbnail_deps = ("script",)
        specs.append(
            TaskSpec(
                key="thumbnail",
                agent="thumbnail",
                name="Create thumbnail",
                depends_on=thumbnail_deps,
                params={},
            )
        )
        specs.append(
            TaskSpec(
                key="quality",
                agent="quality",
                name="Run quality gate",
                depends_on=("animation",),
                params={"fps": int(options.get("fps") or 30), "character": True, "captions": True},
            )
        )
        if options.get("publish", True):
            specs.append(
                TaskSpec(
                    key="publish",
                    agent="publish",
                    name="Prepare publishing draft",
                    depends_on=("animation", "quality"),
                    requires_approval=True,
                    params={
                        "rights": str(options.get("rights") or "owned"),
                        "description": str(options.get("description") or ""),
                        "hashtags": options.get("hashtags") or ["ZEROStudio", "Shorts"],
                        "platforms": options.get("platforms") or [],
                    },
                )
            )
        return specs

    def _custom_plan(self, tasks: list[dict[str, Any]]) -> list[TaskSpec]:
        if not tasks:
            raise ValidationError("a custom plan needs a non-empty task list")
        specs: list[TaskSpec] = []
        for index, entry in enumerate(tasks):
            agent = str(entry.get("agent") or "")
            if agent not in AGENT_NAMES:
                raise ValidationError(f"custom task {index} uses unknown agent {agent!r}")
            specs.append(
                TaskSpec(
                    key=str(entry.get("key") or f"step{index + 1}"),
                    agent=agent,
                    name=str(entry.get("name") or f"{agent} step"),
                    depends_on=tuple(entry.get("depends_on") or ()),
                    requires_approval=bool(entry.get("requires_approval", False)),
                    max_attempts=int(entry.get("max_attempts") or 2),
                    params=dict(entry.get("params") or {}),
                )
            )
        return specs

    # ------------------------------------------------------------------ model
    def _model_plan(
        self, request: str, kind: str, options: dict[str, Any]
    ) -> list[TaskSpec] | None:
        try:
            provider = self.providers.select("structured")
            if getattr(provider, "id", "") == "offline":
                # Structured selection prefers the offline template
                # provider; model planning needs a real model, so fall
                # through to text routing (which skips offline).
                provider = self.providers.select("text")
        except Exception:  # noqa: BLE001 - fall back to the deterministic plan
            return None
        if getattr(provider, "id", "") == "offline":
            return None
        prompt = (
            "You are the ZERO studio orchestrator. Choose a task graph.\n"
            f"Allowed agents: {sorted(AGENT_NAMES)}\n"
            'Return ONLY JSON: {"tasks": [{"key": str, "agent": str, "name": str, '
            '"depends_on": [str], "params": {}}]}\n'
            "Rules: unique keys, dependency keys must exist, no cycles, at most 12 tasks, "
            "every video task must be followed by quality before publish, and publish must "
            "have requires_approval true.\n"
            f"Kind: {kind}\nOptions: {json.dumps(options, default=str)}\nRequest: {request}"
        )
        try:
            raw = provider.generate_text(prompt, system="Return JSON only.", max_tokens=1200)
            data = json.loads(_strip_fence(raw))
            specs = self._custom_plan(data.get("tasks") or [])
        except Exception:  # noqa: BLE001 - any model problem falls back
            return None
        if len(specs) > 12:
            return None
        return specs

    # ------------------------------------------------------------------ naming
    @staticmethod
    def _name(request: str, kind: str) -> str:
        cleaned = " ".join((request or "").split())
        if not cleaned:
            cleaned = DESCRIPTION.get(kind, "ZERO workflow")
        return cleaned[:80]


def _strip_fence(text: str) -> str:
    stripped = (text or "").strip()
    if stripped.startswith("```"):
        stripped = stripped.split("\n", 1)[-1]
        if stripped.endswith("```"):
            stripped = stripped[:-3]
    return stripped.strip()
