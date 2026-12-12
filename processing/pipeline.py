"""Pipeline orchestration: validate -> acquire -> edit -> compile -> draft metadata."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from . import PROJECT_NAME, __version__
from .compiler import Compiler, CompiledResult
from .config import Clip, ClipValidation, Config, load_clips, validate_clips
from .cropper import CropPlan
from .dashboard import DashboardState, print_dashboard, render
from .downloader import Downloader, SourceResult
from .editor import EditedResult, Editor
from .environment import EnvironmentReport, format_report, inspect_environment
from .metadata import build_short_metadata, write_compilation_metadata, write_short_metadata
from .subtitles import whisper_available
from .utils import (
    ZeroError,
    clock,
    disk_free_gb,
    ffmpeg_timestamp,
    human_bytes,
    media_info,
    read_json,
    write_json,
)

LOG = logging.getLogger("zero")


class Pipeline:
    def __init__(
        self,
        config: Config,
        clips_path: str | Path,
        *,
        force: bool = False,
        dashboard: bool = True,
        raw_clips: list[dict[str, Any]] | None = None,
    ) -> None:
        self.config = config
        self.clips_path = Path(clips_path)
        self.force = force
        self.dashboard = dashboard
        self.raw_clips = raw_clips if raw_clips is not None else load_clips(self.clips_path)
        self.validation: ClipValidation = validate_clips(self.raw_clips, config)
        self.state = DashboardState(sources=len(self.raw_clips))
        self.report: EnvironmentReport | None = None
        self.failures: list[dict[str, Any]] = []
        self.outputs: dict[str, Any] = {"shorts": [], "compilation": None, "metadata": []}
        self.started_at = time.time()
        self.started_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        self._last_progress: dict[str, int] = {}

    # ------------------------------------------------------------------ output
    def _show(self, force: bool = False) -> None:
        if self.dashboard:
            print_dashboard(self.state)

    def _phase(self, label: str) -> None:
        self.state.phase = label
        self.state.progress = None
        self._show()

    def _progress(self, label: str, pct: float) -> None:
        self.state.phase = label
        self.state.progress = pct
        bucket = int(pct // 10)
        if self._last_progress.get(label) != bucket:
            self._last_progress[label] = bucket
            LOG.info("%s: %d%%", label, int(pct))

    def _download_progress(self, label: str, done: int, total: int) -> None:
        self.state.downloads_done = done
        self._progress(label, (done / total * 100) if total else 0.0)

    def _record_validation_failures(self) -> None:
        for issue in self.validation.issues:
            for warning in issue.get("warnings", []):
                LOG.warning("clip %s: %s", issue["name"], warning)
            if issue["errors"]:
                error_text = "; ".join(issue["errors"])
                LOG.error("clip %s is not usable: %s", issue["name"], error_text)
                self.failures.append({
                    "clip": issue["name"], "index": issue["index"],
                    "stage": "validation", "error": error_text,
                })

    def _set_environment(self, report: EnvironmentReport) -> None:
        self.report = report
        self.state.environment = report.environment_status
        self.state.dependencies = report.dependencies_status
        for check in report.checks:
            if not check.ok and not check.required:
                LOG.warning("%s: %s", check.label, check.detail)

    def _need_download(self, action: str) -> bool:
        return action in {"download", "edit", "all"} and any(clip.url for clip in self.validation.clips)

    # --------------------------------------------------------------- commands
    def list_clips(self) -> int:
        clips = self.validation.clips
        print(f"[{PROJECT_NAME}] {len(self.raw_clips)} configured clip(s)")
        if not self.raw_clips:
            return 1
        by_index = {clip.index: clip for clip in clips}
        issues = {issue["index"]: issue for issue in self.validation.issues}
        for index in sorted(issues):
            clip = by_index.get(index)
            issue = issues[index]
            status = "OK     " if clip is not None and not issue["errors"] else "INVALID"
            name = issue["name"]
            print(f"\n  {index:02d}  {status}  {name}")
            if clip is not None:
                source = clip.url or str(clip.local_file)
                print(f"      source : {source}")
                print(f"      segment: {ffmpeg_timestamp(clip.start)} - {ffmpeg_timestamp(clip.end)}"
                      f"  ({clock(clip.duration)})")
                print(f"      title  : {clip.title}  [{clip.category}]")
                print(f"      rights : {clip.rights or 'MISSING'}"
                      f"  synthetic={'yes' if clip.synthetic else 'no'}")
                print(f"      output : {clip.output_name}")
            for warning in issue.get("warnings", []):
                print(f"      warning: {warning}")
            for error in issue.get("errors", []):
                print(f"      error  : {error}")
        if self.report and self.report.font.path:
            print(f"\n  title font: {self.report.font.path}")
        return 0 if self.validation.valid else 1

    def check(self) -> int:
        need_download = any(str(raw.get("url", "") or "").strip() for raw in self.raw_clips)
        report = inspect_environment(self.config, need_download=need_download)
        self._set_environment(report)
        print(format_report(report))
        if report.font.path:
            LOG.info("title font: %s", report.font.path)
        return 0 if report.ready else 2

    def dry_run(self, action: str, *, dashboard: bool = True) -> int:
        need_download = self._need_download(action)
        report = inspect_environment(self.config, need_download=need_download, check_writable=False)
        self._set_environment(report)
        self.state.environment = report.environment_status
        self.state.dependencies = report.dependencies_status
        if dashboard:
            print(format_report(report))
            self._show()
        self._record_validation_failures()

        print(f"\n[{PROJECT_NAME}] DRY RUN — {action}: no files will be downloaded, written, or rendered")
        valid = self.validation.clips
        if not valid:
            print("  no valid clips; fix the validation errors above")
            return 2 if not report.ready else 1

        probe_failures = 0
        if report.binaries.ffprobe:
            for clip in valid:
                status = "planned"
                if clip.local_file is not None:
                    try:
                        media = media_info(report.binaries.ffprobe, clip.local_file)
                        if clip.start >= media["duration"] or clip.end > media["duration"] + 0.25:
                            status = "SOURCE RANGE ERROR"
                            probe_failures += 1
                        else:
                            status = f"source ok ({media['width']}x{media['height']}, {media['duration']:.2f}s)"
                    except Exception as exc:  # noqa: BLE001 - report probe failure
                        status = f"probe failed: {exc}"
                        probe_failures += 1
                print(f"  {clip.index:02d} {clip.title[:44]:<44} {status}")
                print(
                    f"     -> {self.config.get('video.width')}x{self.config.get('video.height')} | "
                    f"{ffmpeg_timestamp(clip.start)}-{ffmpeg_timestamp(clip.end)} | "
                    f"out: {clip.output_name}"
                )
                if action == "compile":
                    existing = self.config.path("paths.output_shorts") / clip.output_name
                    print(f"     existing short: {'yes' if existing.is_file() else 'MISSING'} ({existing.name})")

        if action in {"download", "edit", "all"} and not report.binaries.ytdlp:
            if any(clip.url for clip in valid):
                print("  yt-dlp is missing: URL sources cannot be acquired")
                probe_failures += 1
        if whisper_available():
            print("  optional captions: faster-whisper is installed")
        else:
            print("  optional captions: faster-whisper is not installed (manual captions still work)")
        if not report.font.ok:
            print("  note: no title font resolved; Pillow's default font would be used")

        blockers = [c for c in report.checks if c.required and not c.ok]
        if blockers or self.failures or probe_failures:
            print(f"\n  dry run verdict: BLOCKED ({len(blockers)} environment, "
                  f"{len(self.failures)} clip, {probe_failures} source issue(s))")
            return 1
        print("\n  dry run verdict: READY")
        return 0

    def production(self, action: str) -> int:
        if action not in {"download", "edit", "compile", "all"}:
            raise ZeroError(f"unknown action {action!r}")
        report = inspect_environment(self.config, need_download=self._need_download(action), check_writable=True)
        self._set_environment(report)
        print(format_report(report))
        self._show()
        if not report.ready:
            self._finalise(action, status="blocked")
            return 2

        self._record_validation_failures()
        clips = self.validation.clips
        if not clips:
            LOG.error("no valid clips to process")
            print("\nNo usable clips. Run 'python main.py --list' and fix the errors above.")
            self._finalise(action, status="failed")
            return 1

        sources: list[SourceResult] = []
        results: list[EditedResult] = []

        if action in {"download", "edit", "all"}:
            self._phase("Acquiring footage")
            downloader = Downloader(self.config, report.binaries, force=self.force,
                                    progress=self._download_progress)
            sources, download_failures = downloader.prepare_all(clips)
            self.failures.extend(download_failures)
            self.state.downloads_done = len(sources)
            LOG.info("acquisition complete: %s/%s clip(s) ready", len(sources), len(clips))
            if action == "download":
                self._phase("Acquisition finished")
                self._finalise(action)
                return 0 if not self.failures else 1

        if action in {"edit", "all"}:
            if not sources:
                LOG.error("no acquired footage to edit")
                self._finalise(action, status="failed")
                return 1
            self._phase("Rendering vertical shorts")
            editor = Editor(self.config, report.binaries, force=self.force, progress=self._progress)
            results, edit_failures = editor.render_all(sources)
            self.failures.extend(edit_failures)
            self.state.processed_done = len(results)
            metadata_dir = self.config.path("paths.output_metadata")
            for result in results:
                meta_path = write_short_metadata(metadata_dir, result, self.config)
                self.outputs["shorts"].append(str(result.path))
                self.outputs["metadata"].append(str(meta_path))
            LOG.info("rendering complete: %s/%s short(s)", len(results), len(sources))
            if action == "edit":
                self._phase("Editing finished")
                self._finalise(action)
                return 0 if not self.failures else 1

        if action == "compile":
            self._phase("Collecting existing shorts")
            results, existing_failures = self._load_existing_results(clips)
            self.failures.extend(existing_failures)
            self.state.processed_done = len(results)

        compilation: CompiledResult | None = None
        if bool(self.config.get("compilation.enabled", True)) and results:
            self._phase("Compiling")
            try:
                compiler = Compiler(self.config, report.binaries, force=self.force, progress=self._progress)
                compilation = compiler.compile(results)
                self.outputs["compilation"] = str(compilation.path)
                self.state.compilation = "DONE"
                metadata_dir = self.config.path("paths.output_metadata")
                meta_path = write_compilation_metadata(
                    metadata_dir, compilation.path, compilation.media, results, self.config,
                    warnings=compilation.warnings,
                )
                self.outputs["metadata"].append(str(meta_path))
            except Exception as exc:  # noqa: BLE001 - compilation failure must be reported
                LOG.error("compilation failed: %s", exc)
                self.failures.append({"clip": None, "index": None, "stage": "compile", "error": str(exc)})
                self.state.compilation = "FAILED"
        else:
            self.state.compilation = "DISABLED" if not bool(self.config.get("compilation.enabled", True)) else "SKIPPED"
            LOG.warning("compilation %s", self.state.compilation.lower())

        self._phase("Production finished")
        self._finalise(action)
        return 0 if not self.failures else 1

    # ----------------------------------------------------------------- helpers
    def _load_existing_results(self, clips: Iterable[Clip]) -> tuple[list[EditedResult], list[dict[str, Any]]]:
        if not self.report or not self.report.binaries.ffprobe:
            raise ZeroError("FFprobe is required to compile existing shorts")
        shorts_dir = self.config.path("paths.output_shorts")
        metadata_dir = self.config.path("paths.output_metadata")
        results: list[EditedResult] = []
        failures: list[dict[str, Any]] = []
        for clip in clips:
            path = shorts_dir / clip.output_name
            if not path.is_file():
                failures.append({
                    "clip": clip.name, "index": clip.index, "stage": "compile",
                    "error": f"rendered short is missing: {path.name}; run --edit first",
                })
                LOG.error("missing rendered short for %s", clip.name)
                continue
            media = media_info(self.report.binaries.ffprobe, path)
            if not (
                media.get("has_video") and media.get("has_audio")
                and int(media.get("width", 0)) == self.config.width
                and int(media.get("height", 0)) == self.config.height
                and float(media.get("duration", 0)) >= clip.duration - 0.75
            ):
                failures.append({
                    "clip": clip.name, "index": clip.index, "stage": "compile",
                    "error": f"existing short failed verification: {media.get('width')}x{media.get('height')}, "
                             f"{media.get('duration')}s, audio={media.get('has_audio')}",
                })
                continue
            sidecar = read_json(metadata_dir / f"{path.stem}_edit.json", {}) or {}
            crop_raw = sidecar.get("crop") or {}
            crop = CropPlan(
                filters=[],
                source=tuple(crop_raw.get("source") or [media["width"], media["height"]]),
                target=(self.config.width, self.config.height),
                scaled=tuple(crop_raw.get("scaled") or [self.config.width, self.config.height]),
                offset=tuple(crop_raw.get("offset") or [0, 0]),
                position=float(crop_raw.get("position", 0.5)),
                mode=str(crop_raw.get("mode", "unknown")),
                detail=str(crop_raw.get("detail", "loaded from existing render")),
            )
            results.append(EditedResult(
                clip=clip, path=path, media=media, crop=crop,
                captions_source=str((sidecar.get("captions") or {}).get("source", "unknown")),
                reused=True, duration=clip.duration,
                warnings=list(sidecar.get("warnings") or []),
            ))
        return results, failures

    def _finalise(self, action: str, status: str | None = None) -> None:
        if status is None:
            status = "ok" if not self.failures else ("partial" if (self.outputs["shorts"] or self.outputs["compilation"]) else "failed")
        summary = {
            "project": PROJECT_NAME,
            "version": __version__,
            "action": action,
            "status": status,
            "force": self.force,
            "started_at": self.started_iso,
            "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "elapsed_seconds": round(time.time() - self.started_at, 2),
            "environment": self.report.as_dict() if self.report else None,
            "sources": {
                "total": len(self.raw_clips),
                "valid": len(self.validation.clips),
                "issues": self.validation.issues,
            },
            "downloads_done": self.state.downloads_done,
            "processed_done": self.state.processed_done,
            "compilation": self.outputs["compilation"],
            "outputs": self.outputs,
            "failures": self.failures,
        }
        if self.state.progress is None:
            self.state.progress = 100.0
        self.state.compilation = self.state.compilation if self.state.compilation != "PENDING" else "SKIPPED"
        try:
            metadata_dir = self.config.path("paths.output_metadata")
            metadata_dir.mkdir(parents=True, exist_ok=True)
            summary_path = metadata_dir / f"run_{time.strftime('%Y%m%d_%H%M%S')}.json"
            write_json(summary_path, summary)
            self.outputs["metadata"].append(str(summary_path))
            LOG.info("run summary: %s", summary_path)
        except OSError as exc:
            LOG.warning("could not write run summary: %s", exc)

        print("\n" + render(self.state))
        print(f"\n[{PROJECT_NAME}] {action}: {status.upper()}"
              f"  ({len(self.outputs['shorts'])} short(s), "
              f"{'compilation' if self.outputs['compilation'] else 'no compilation'})")
        if self.failures:
            print(f"  {len(self.failures)} failure(s):")
            for failure in self.failures:
                print(f"  - [{failure['stage']}] {failure.get('clip') or 'pipeline'}: {failure['error']}")
        if self.outputs["compilation"]:
            print(f"  compilation: {self.outputs['compilation']}")
        if self.outputs["shorts"]:
            print("  shorts:")
            for path in self.outputs["shorts"]:
                print(f"  - {path}")
        if self.outputs["metadata"]:
            print(f"  metadata: {len(self.outputs['metadata'])} file(s) in {self.config.path('paths.output_metadata')}")
