"""The thirteen specialist agents.

Each agent is a thin, validating adapter over one studio. Business logic lives in
the studio; the agent turns a :class:`TaskMessage` into a studio call, checks the
inputs exist, and reports structured output plus artifacts.

Agents never call each other. Dependencies arrive as ``msg.upstream``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..errors import AgentError, ValidationError
from .base import Agent, AgentContext, AgentResult, TaskMessage


def _normalise_words(text: str) -> str:
    return " ".join("".join(ch if ch.isalnum() or ch.isspace() else " " for ch in text.lower()).split())


def _require(params: dict[str, Any], key: str, hint: str = "") -> Any:
    value = params.get(key)
    if value in (None, "", []):
        raise AgentError(f"missing required parameter {key!r}. {hint}".strip())
    return value


def _first_asset(ctx: AgentContext, kind: str = "video") -> dict[str, Any]:
    assets = ctx.assets.list(ctx.project_id, kind=kind)
    if not assets:
        raise AgentError(f"no {kind} asset in this project; import one first")
    return assets[0].to_dict()


class AssetAgent(Agent):
    name = "asset"
    title = "Asset Agent"
    description = "Imports or verifies project media and reports licence coverage."

    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        studio = ctx.studio("assets")
        paths = msg.params.get("paths") or []
        imported: list[dict[str, Any]] = []
        for entry in paths:
            if isinstance(entry, str):
                source, meta = entry, {}
            else:
                source, meta = entry.get("path"), {k: v for k, v in entry.items() if k != "path"}
            if not Path(source).is_file():
                raise AgentError(f"cannot import missing file: {source}")
            ctx.progress(0.2 + 0.6 * (imported.__len__() / max(1, len(paths))))
            imported.append(studio.import_media(ctx.project_id, source, **meta))
        verification = studio.verify(ctx.project_id)
        result = AgentResult(
            output={
                "imported": imported,
                "verification": verification,
                "usage": studio.usage(ctx.project_id),
            },
            summary=f"{len(imported)} asset(s) imported; project verification "
                    f"{'clean' if verification['ok'] else 'has problems'}",
        )
        if not verification["ok"]:
            result.warnings.append("some assets failed verification")
        for asset in imported:
            result.artifact("asset", asset["path"], asset["kind"])
        return result


class TimelineAgent(Agent):
    name = "timeline"
    title = "Timeline Agent"
    description = "Builds the shared timeline from imported clips."

    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        studio = ctx.studio("timeline")
        clips = msg.params.get("clips")
        if msg.params.get("clear", True):
            studio.clear(ctx.project_id)
        created = []
        if clips:
            for entry in clips:
                asset_id = entry.get("asset_id") or _first_asset(ctx)["id"]
                created.append(
                    studio.add_clip(
                        ctx.project_id,
                        asset_id,
                        start=float(entry.get("start") or 0.0),
                        duration=float(entry.get("duration") or 0.0),
                        label=str(entry.get("label") or ""),
                    )
                )
        else:
            assets = ctx.assets.list(ctx.project_id, kind="video")
            if not assets:
                raise AgentError("no video assets to place on the timeline")
            for asset in assets:
                created.append(
                    studio.add_clip(
                        ctx.project_id,
                        asset.id,
                        start=0.0,
                        duration=min(float(asset.duration or 5.0), 15.0),
                        label=Path(asset.path).stem,
                    )
                )
        state = studio.read(ctx.project_id)
        validation = studio.validate(ctx.project_id)
        result = AgentResult(
            output={
                "timeline": state,
                "clips": [c["clip"] for c in created],
                "validation": validation,
                "duration": state["computed_duration"],
            },
            summary=f"timeline holds {len(created)} clip(s), {state['computed_duration']:.1f}s total",
        )
        if not validation["ok"]:
            result.warnings.extend(validation["problems"])
        return result


class ScriptAgent(Agent):
    name = "script"
    title = "Script Agent"
    description = "Produces a beat sheet and scene plan without inventing facts."

    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        studio = ctx.studio("story")
        ctx.progress(0.2)
        story = studio.outline(
            ctx.project_id,
            msg.params.get("request") or msg.request,
            kind=str(msg.params.get("kind") or "short"),
            scenes=int(msg.params.get("scenes") or 4),
            use_model=bool(msg.params.get("use_model", True)),
        )
        ctx.progress(0.9)
        output: dict[str, Any] = {
            "story": story,
            "scenes": story.get("scenes") or [],
            "provider": story.get("provider"),
        }
        result = AgentResult(
            output=output,
            summary=f"story outline with {len(story.get('scenes') or [])} scene(s) "
                    f"via {story.get('provider')}",
        )
        if story.get("provider") == "offline-template":
            result.warnings.append(
                "no language model available; narration slots are placeholders by design"
            )
        result.artifact("document", Path(ctx.project_dir()) / "story.json", "story")

        script = msg.params.get("script")
        if script:
            ctx.progress(0.95)
            narration = studio.narrate_script(
                ctx.project_id,
                script,
                voice=str(msg.params.get("narration_voice") or ""),
                rate=msg.params.get("narration_rate"),
            )
            output["narration"] = narration
            output["script"] = narration.get("script")
            output["sections"] = narration.get("sections") or []
            output["boundaries"] = narration.get("boundaries") or []
            if narration.get("captions"):
                output["captions"] = narration["captions"]
            for warning in narration.get("warnings") or []:
                result.warnings.append(str(warning))
            result.artifact("audio", narration["audio"], "scripted narration voiceover")
            result.artifact("document", Path(ctx.project_dir()) / "script.json", "video script")
            result.summary += (
                f"; scripted narration {narration['duration']:.1f}s in "
                f"{len(narration.get('sections') or [])} section(s) "
                f"via {narration.get('tts_provider') or 'windows_sapi'}")
            return result

        narration_text = str(msg.params.get("narration_text") or "")
        narration_audio = str(msg.params.get("narration_audio") or "")
        if narration_text or narration_audio:
            ctx.progress(0.95)
            narration = studio.narrate_with_captions(
                ctx.project_id,
                text=narration_text,
                audio_path=narration_audio,
                voice=str(msg.params.get("narration_voice") or ""),
                rate=msg.params.get("narration_rate"),
                name=str(msg.params.get("narration_name") or "narration"),
            )
            output["narration"] = narration
            if narration.get("captions"):
                output["captions"] = narration["captions"]
            if narration.get("transcription_error"):
                result.warnings.append(
                    "narration audio was produced but could not be transcribed "
                    f"({narration['transcription_error']}); captions fall back to scene timing"
                )
            elif narration_text:
                supplied = _normalise_words(narration_text)
                heard = _normalise_words(narration.get("text") or "")
                if supplied and heard and supplied != heard:
                    result.warnings.append(
                        "transcript differs from the supplied narration text; "
                        "burnt captions use the words actually heard")
            result.artifact("audio", narration["audio"], "narration voiceover")
            result.summary += (
                f"; narration voiceover {narration['duration']:.1f}s "
                f"via {narration.get('tts_provider') or 'supplied audio'}")
        return result


class CharacterAgent(Agent):
    name = "character"
    title = "Character Agent"
    description = "Defines and renders the Young Master's 3D pose sheet."

    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        studio = ctx.studio("character")
        overrides = dict(msg.params.get("spec") or {})
        if overrides:
            studio.define(ctx.project_id, **overrides)
        ctx.progress(0.15)
        render = studio.render(
            ctx.project_id,
            frames=int(msg.params.get("frames") or 30),
            width=int(msg.params.get("width") or 540),
            height=int(msg.params.get("height") or 960),
            tag=str(msg.params.get("tag") or "young-master"),
            quality=str(msg.params.get("quality") or "final"),
        )
        ctx.progress(0.95)
        result = AgentResult(
            output=render,
            summary=f"rendered {render['frames']} poses ({render['triangles']} triangles) "
                    f"in {render.get('render_seconds', 0)}s",
        )
        result.artifact("image", render["preview"], "character pose")
        result.artifact("document", render["manifest"], "character manifest")
        return result


class VideoAgent(Agent):
    name = "video"
    title = "Video Agent"
    description = "Renders the vertical short from an imported source."

    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        studio = ctx.studio("video")
        source = msg.params.get("source")
        if not source:
            upstream_timeline = msg.dep("timeline")
            clips = upstream_timeline.get("clips") or []
            source = clips[0]["path"] if clips else _first_asset(ctx)["path"]
        if not Path(source).is_file():
            raise AgentError(f"source video is missing: {source}")

        spec = dict(msg.params.get("spec") or {})
        spec.setdefault("title", msg.params.get("title") or msg.request[:60])
        script_output = msg.dep("script")
        narration = script_output.get("narration") or {}
        if not spec.get("voiceover") and narration.get("audio"):
            spec["voiceover"] = narration["audio"]
        duration = float(msg.params.get("duration") or 0.0)
        if duration <= 0:
            narration_duration = float(narration.get("duration") or 0.0)
            if narration_duration > 0:
                duration = narration_duration
            else:
                duration = float(msg.dep("education").get("total_duration") or 8.0)
        spec.setdefault("duration", duration)
        spec.setdefault("start", float(msg.params.get("start") or 0.0))
        if not spec.get("music"):
            music = msg.dep("music").get("path")
            if music:
                spec["music"] = music
        if not spec.get("captions") and narration.get("captions"):
            # Real heard timings from the narration, clamped to the clip.
            clamped: list[list[Any]] = []
            for start, end, text in narration["captions"]:
                start_f, end_f = float(start), min(float(end), duration)
                if end_f > start_f and str(text).strip():
                    clamped.append([round(start_f, 3), round(end_f, 3), str(text)])
            if clamped:
                spec["captions"] = clamped
        if not spec.get("captions"):
            lesson_captions = msg.dep("education").get("captions") or []
            if lesson_captions:
                spec["captions"] = [list(c) for c in lesson_captions]
        if not spec.get("captions"):
            story_scenes = msg.dep("script").get("scenes") or []
            captions: list[tuple[float, float, str]] = []
            offset = 0.0
            for scene in story_scenes:
                text = str(scene.get("narration") or "").strip()
                length = float(scene.get("duration") or 4.0)
                if text and not text.startswith("["):
                    captions.append((round(offset, 2), round(offset + min(3.2, length), 2), text))
                offset += length
            spec["captions"] = captions

        # Optional generated background (palette/recipe) replaces the timeline
        # source; optional script boundaries become timed template cards.
        palette = str(spec.pop("palette", "") or "")
        background_info: dict[str, Any] | None = None
        background = spec.pop("background", None)
        if background is not None:
            width_v = int(spec.get("width") or 1080)
            height_v = int(spec.get("height") or 1920)
            try:
                if isinstance(background, dict):
                    palette = palette or str(background.get("palette") or "")
                    background_info = studio.background(
                        ctx.project_id, palette=palette,
                        recipe=str(background.get("recipe") or "gradient"),
                        seed=int(background.get("seed") or 7),
                        seconds=float(background.get("seconds") or duration),
                        source=str(background.get("source") or ""),
                        width=width_v, height=height_v,
                    )
                elif Path(str(background)).is_file() and Path(str(background)).suffix.lower() in {
                        ".mp4", ".mov", ".mkv", ".webm"}:
                    background_info = {"path": "", "video": str(background),
                                       "palette": palette, "recipe": "supplied-video"}
                elif Path(str(background)).is_file():
                    background_info = studio.background(
                        ctx.project_id, palette=palette, recipe="photo",
                        seconds=duration, source=str(background),
                        width=width_v, height=height_v,
                    )
                else:
                    palette = str(background) if not palette else palette
                    background_info = studio.background(
                        ctx.project_id, palette=palette, seconds=duration,
                        width=width_v, height=height_v,
                    )
            except Exception as exc:  # noqa: BLE001 - surfaced as task failure
                raise AgentError(f"background generation failed: {exc}") from exc
            chosen = (background_info or {}).get("video") or (background_info or {}).get("path")
            if chosen:
                source = chosen

        boundaries = script_output.get("boundaries") or narration.get("boundaries") or []
        if boundaries and not spec.get("overlays"):
            spec["overlays"] = studio.cards(
                ctx.project_id, boundaries, palette=palette,
                width=int(spec.get("width") or 1080),
                height=int(spec.get("height") or 1920),
            )

        ctx.progress(0.2)
        report = studio.render(ctx.project_id, source, spec)
        ctx.progress(0.95)
        result = AgentResult(
            output={"video": report["output"], "media": report["media"], "spec": report["spec"],
                    "voiceover": spec.get("voiceover", ""),
                    "background": background_info,
                    "overlays": spec.get("overlays") or [],
                    "palette": palette},
            summary=f"rendered {report['media']['width']}x{report['media']['height']} "
                    f"{report['rendered_duration']:.2f}s"
                    + (" with narration voiceover" if spec.get("voiceover") else "")
                    + (f" on generated {background_info.get('recipe', 'background')}"
                       if background_info else "")
                    + (f" with {len(spec.get('overlays') or [])} section card(s)"
                       if spec.get("overlays") else ""),
        )
        if not report["duration_ok"]:
            result.warnings.append(
                f"duration {report['rendered_duration']}s differs from the requested "
                f"{report['expected_duration']}s"
            )
        result.artifact("video", report["output"], "vertical short")
        return result


class MusicAgent(Agent):
    name = "music"
    title = "Music Agent"
    description = "Synthesises an original, sample-free music bed."

    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        studio = ctx.studio("music")
        ctx.progress(0.3)
        manifest = studio.create(
            ctx.project_id,
            bpm=int(msg.params.get("bpm") or 92),
            bars=int(msg.params.get("bars") or 8),
            key=str(msg.params.get("key") or "A"),
            mode=str(msg.params.get("mode") or "minor"),
            style=str(msg.params.get("style") or "cinematic"),
            seed=int(msg.params.get("seed") or 7),
            name=str(msg.params.get("name") or "original_bed"),
        )
        ctx.progress(0.9)
        result = AgentResult(
            output=manifest,
            summary=f"{manifest['duration']:.1f}s original bed at {manifest['bpm']} bpm, "
                    f"peak {manifest['peak_dbfs']} dBFS",
        )
        result.artifact("audio", manifest["path"], "music bed")
        return result


class AnimationAgent(Agent):
    name = "animation"
    title = "Animation Agent"
    description = "Composites the 3D character into the rendered short."

    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        studio = ctx.studio("animation")
        video = msg.params.get("video") or msg.dep("video").get("video")
        if not video:
            raise AgentError("no rendered video to animate; run the video step first")
        sprite_dir = msg.params.get("sprite_dir") or msg.dep("character").get("sprite_dir")
        ctx.progress(0.2)
        composition = studio.composite(
            ctx.project_id,
            video,
            sprite_dir=sprite_dir,
            fps=int(msg.params.get("fps") or 30),
        )
        ctx.progress(0.8)
        check = studio.check(composition["video"], samples=int(msg.params.get("samples") or 4))
        ctx.progress(0.95)
        result = AgentResult(
            output={**composition, "presence": check},
            summary=f"character composited; presence {check['verdict']} "
                    f"(worst match {check['worst_match']})",
        )
        if not check["passed"]:
            raise AgentError(
                f"character is not visible in the exported video (worst match "
                f"{check['worst_match']} < {check['threshold']})"
            )
        result.artifact("video", composition["video"], "character composite")
        result.artifact("document", composition["composition"], "overlay manifest")
        return result


class SubtitleAgent(Agent):
    name = "subtitle"
    title = "Subtitle Agent"
    description = "Writes SRT and styled ASS captions."

    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        studio = ctx.studio("subtitle")
        entries = msg.params.get("captions") or []
        if not entries:
            lesson = msg.dep("education")
            entries = lesson.get("captions") or []
        if not entries:
            story = msg.dep("script")
            offset = 0.0
            for scene in story.get("scenes") or []:
                text = str(scene.get("narration") or "").strip()
                length = float(scene.get("duration") or 3.0)
                if text and not text.startswith("["):
                    entries.append({"start": offset, "end": offset + min(3.0, length), "text": text})
                offset += length
        if not entries:
            raise AgentError("no caption text available; supply captions explicitly")
        ctx.progress(0.5)
        written = studio.write(ctx.project_id, entries, name=str(msg.params.get("name") or "captions"))
        result = AgentResult(
            output=written,
            summary=f"{written['count']} caption(s) written as SRT and ASS",
        )
        result.artifact("document", written["srt"], "captions")
        result.artifact("document", written["ass"], "styled captions")
        return result


class ThumbnailAgent(Agent):
    name = "thumbnail"
    title = "Thumbnail Agent"
    description = "Creates the branded vertical thumbnail."

    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        studio = ctx.studio("thumbnail")
        title = msg.params.get("title") or msg.dep("script").get("story", {}).get("title") or msg.request
        created = studio.create(
            ctx.project_id,
            str(title),
            subtitle=str(msg.params.get("subtitle") or ""),
            name=str(msg.params.get("name") or "thumbnail.png"),
        )
        result = AgentResult(
            output=created,
            summary=f"thumbnail {created['size'][0]}x{created['size'][1]}",
        )
        result.artifact("image", created["path"], "thumbnail")
        return result


class EducationAgent(Agent):
    name = "education"
    title = "Education Agent"
    description = "Builds lesson scenes, captions and a quiz from supplied facts."

    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        studio = ctx.studio("education")
        lesson = studio.lesson(
            ctx.project_id,
            str(msg.params.get("topic") or msg.request),
            points=[str(p) for p in (msg.params.get("points") or [])],
            scene_seconds=float(msg.params.get("scene_seconds") or 8.0),
            sources=[str(s) for s in (msg.params.get("sources") or [])],
            quiz=list(msg.params.get("quiz") or []),
        )
        captions = studio.captions(lesson)
        result = AgentResult(
            output={**lesson, "captions": captions},
            summary=f"lesson with {len(lesson['scenes'])} scene(s), "
                    f"{lesson['total_duration']:.1f}s, {len(captions)} caption(s)",
        )
        if not lesson["sources"]:
            result.warnings.append("no sources linked; add them before publishing")
        result.artifact("document", Path(ctx.project_dir()) / "lesson.json", "lesson")
        return result


class ArchitectureAgent(Agent):
    name = "architecture"
    title = "Architecture Agent"
    description = "Renders an architectural scene from data."

    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        studio = ctx.studio("architecture")
        ctx.progress(0.15)
        built = studio.build(
            ctx.project_id,
            msg.params.get("scene"),
            frames=int(msg.params.get("frames") or 36),
            width=int(msg.params.get("width") or 640),
            height=int(msg.params.get("height") or 360),
            encode=bool(msg.params.get("encode", True)),
            fps=int(msg.params.get("fps") or 24),
        )
        ctx.progress(0.95)
        result = AgentResult(
            output=built,
            summary=f"{built['triangles']} triangles, {built['frames']} orbit frames",
        )
        result.artifact("image", built["preview"], "architecture preview")
        if built.get("video"):
            result.artifact("video", built["video"], "architecture orbit")
        return result


class QualityAgent(Agent):
    name = "quality"
    title = "Quality Agent"
    description = "Measures the deliverable and returns a PASS/FAIL verdict."

    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        studio = ctx.studio("quality")
        video = (
            msg.params.get("video")
            or msg.dep("animation").get("video")
            or msg.dep("architecture").get("video")
            or msg.dep("video").get("video")
        )
        if not video:
            raise AgentError("no video to assess")
        character = msg.params.get("character")
        if character is None:
            character = "animation" in msg.upstream
        ctx.progress(0.3)
        report = studio.assess(
            video,
            character=bool(character),
            caption=None if msg.params.get("captions") is None else bool(msg.params.get("captions")),
            expected_fps=int(msg.params.get("fps") or 30),
            expected_size=tuple(msg.params["size"]) if msg.params.get("size") else None,
        )
        ctx.progress(0.9)
        ctx.projects.write_json(ctx.project_id, "quality.json", report)
        ctx.progress(0.95)
        result = AgentResult(
            output=report,
            summary=f"{report['verdict']} — score {report['score']}/100 "
                    f"({len(report['failures'])} failure(s), {len(report['warnings'])} warning(s))",
        )
        result.artifact("document", Path(ctx.project_dir()) / "quality.json", "quality report")
        if report["verdict"] != "PASS":
            raise AgentError("quality gate failed: " + "; ".join(report["failures"]))
        return result


class PublishAgent(Agent):
    name = "publish"
    title = "Publish Agent"
    description = "Assembles a draft upload package. Cannot publish."

    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        studio = ctx.studio("publish")
        video = msg.params.get("video") or msg.dep("animation").get("video") or msg.dep("video").get("video")
        title = msg.params.get("title")
        if not title:
            story = msg.dep("script").get("story") or {}
            title = story.get("title") or msg.request[:70]
        package = studio.draft(
            ctx.project_id,
            title=str(title),
            video=str(video or ""),
            description=str(msg.params.get("description") or ""),
            hashtags=[str(t) for t in (msg.params.get("hashtags") or [])],
            rights=str(msg.params.get("rights") or "owned"),
            attribution=str(msg.params.get("attribution") or ""),
            platforms=[str(p) for p in (msg.params.get("platforms") or [])],
        )
        result = AgentResult(
            output=package,
            summary="draft package created; nothing was uploaded",
        )
        result.artifact("document", package["draft"], "publishing draft")
        return result


SPECIALIST_AGENTS: list[type[Agent]] = [
    AssetAgent,
    TimelineAgent,
    ScriptAgent,
    CharacterAgent,
    VideoAgent,
    MusicAgent,
    AnimationAgent,
    SubtitleAgent,
    ThumbnailAgent,
    EducationAgent,
    ArchitectureAgent,
    QualityAgent,
    PublishAgent,
]


def build_agent_registry() -> dict[str, Agent]:
    """Instantiate one of each specialist, keyed by agent name."""
    return {cls.name: cls() for cls in SPECIALIST_AGENTS}


__all__ = [
    "SPECIALIST_AGENTS",
    "AnimationAgent",
    "ArchitectureAgent",
    "AssetAgent",
    "CharacterAgent",
    "EducationAgent",
    "MusicAgent",
    "PublishAgent",
    "QualityAgent",
    "ScriptAgent",
    "SubtitleAgent",
    "ThumbnailAgent",
    "TimelineAgent",
    "VideoAgent",
    "build_agent_registry",
]
