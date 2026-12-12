"""Video & Shorts pipeline (Phase 9): render preflight and manifest.

Read-only planning layer over the existing short pipeline (planner,
Phase 5 contracts, Phase 8 character intelligence, assets, scripting).
``preflight()`` answers whether this machine/project/footage can render
the requested short, and what the render spec would be, without rendering:

- toolchain checks (FFmpeg/FFprobe, title font);
- footage check: project video assets exist and their total duration
  covers the estimated narration (script sections or an explicit duration);
- character check: Phase 8 analysis must be placement-ready when a
  character is required (exported presence is still proven later by the
  compositor validator — preflight never claims it);
- contract check on the deterministic short plan;
- the render spec (1080x1920, 30 fps, CRF 20 defaults from ``ShortSpec``),
  section timing boundaries for scripted shorts, and a deterministic
  output filename.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from . import scripting
from .agents.contracts import validate_specs
from .character_intelligence import CharacterIntelligence
from .core.media import find_binary
from .core.projects import slugify
from .errors import ValidationError
from .render_video import ShortSpec

TITLE_FONT = Path("C:/Windows/Fonts/impact.ttf")
LOW_DISK_BYTES = 1 << 30


def _check(name: str, ok: bool, detail: str, severity: str = "warning") -> dict[str, Any]:
    return {"check": name, "ok": bool(ok), "detail": detail, "severity": severity}


class ShortsPipeline:
    """Preflight/manifest builder for vertical shorts on a ZeroStudio."""

    def __init__(self, studio: Any) -> None:
        self.studio = studio

    def preflight(
        self,
        project_id: str,
        request: str,
        *,
        options: dict[str, Any] | None = None,
        require_character: bool = True,
        duration: float | None = None,
    ) -> dict[str, Any]:
        studio = self.studio
        project = studio.projects.get(project_id)  # NotFound propagates
        if not str(request or "").strip():
            raise ValidationError("request must not be empty")
        if duration is not None:
            if isinstance(duration, bool) or not isinstance(duration, (int, float)):
                raise ValidationError("duration must be a number of seconds")
            if not (0 < float(duration) <= 86400):
                raise ValidationError("duration must be > 0 and <= 86400 seconds")
        options = dict(options or {})

        name, specs, _meta = studio.orchestrator.plan(
            request, kind="short", options=options, use_model=False)
        problems = validate_specs(specs)

        sections, narration_est = self._section_timing(options.get("script"))
        if narration_est <= 0 and duration is not None:
            narration_est = float(duration)

        videos = studio.assets.list(project_id, kind="video")
        footage_seconds = round(sum(float(a.duration or 0.0) for a in videos), 3)

        checks: list[dict[str, Any]] = []
        ffmpeg = find_binary("ffmpeg")
        checks.append(_check("ffmpeg", bool(ffmpeg), ffmpeg or "not found on PATH",
                             severity="required"))
        ffprobe = find_binary("ffprobe")
        checks.append(_check("ffprobe", bool(ffprobe), ffprobe or "not found on PATH",
                             severity="required"))
        checks.append(_check(
            "title_font", TITLE_FONT.is_file(),
            str(TITLE_FONT) if TITLE_FONT.is_file() else "impact.ttf missing"))
        checks.append(_check(
            "video_assets", bool(videos),
            f"{len(videos)} video asset(s), {footage_seconds:.1f}s total"
            if videos else "no video assets imported; import footage first",
            severity="required"))
        if videos and narration_est > 0:
            checks.append(_check(
                "footage_duration", footage_seconds >= narration_est,
                f"footage {footage_seconds:.1f}s vs narration estimate "
                f"{narration_est:.1f}s",
                severity="required"))
        intel = CharacterIntelligence(studio).analyze(project_id)
        checks.append(_check(
            "character", intel["ready"],
            f"Young Master preset={intel['quality']['preset']}, "
            f"triangles={intel['triangles']}, fits={intel['placement']['fits']}",
            severity="required" if require_character else "warning"))
        checks.append(_check(
            "contracts", not problems,
            "plan wiring valid" if not problems else "; ".join(problems),
            severity="required"))
        try:
            free = shutil.disk_usage(studio.config.data_dir).free
            checks.append(_check("disk_space", free >= LOW_DISK_BYTES,
                                 f"{free / 1e9:.1f} GB free on the data drive"))
        except OSError:
            pass

        required_failed = [c for c in checks if not c["ok"] and c["severity"] == "required"]
        spec = ShortSpec()
        return {
            "project_id": project_id,
            "project_name": project.name,
            "request": request,
            "plan_name": name,
            "spec": {
                "width": spec.width, "height": spec.height, "fps": spec.fps,
                "crf": spec.crf, "preset": spec.preset, "crop": spec.crop,
            },
            "output_name": f"{slugify(request)}.mp4",
            "checks": checks,
            "contract_problems": problems,
            "sections": sections,
            "totals": {
                "footage_seconds": footage_seconds,
                "video_assets": len(videos),
                "narration_est_seconds": round(narration_est, 3),
            },
            "can_render": not required_failed,
            "blockers": [c["detail"] for c in required_failed],
        }

    @staticmethod
    def _section_timing(raw_script: Any) -> tuple[list[dict[str, Any]], float]:
        if not raw_script:
            return [], 0.0
        normalized = scripting.normalize_script(raw_script)
        sections = normalized.get("sections") or []
        durations = [float(s.get("estimated_duration") or 0.0) for s in sections]
        gaps = [scripting.role_profile(s["role"])["gap_after"] for s in sections[:-1]]
        starts = scripting.section_starts(durations, gaps)
        timing = [
            {
                "role": s.get("role"),
                "start": starts[i],
                "end": round(starts[i] + durations[i], 3),
                "est_seconds": round(durations[i], 1),
            }
            for i, s in enumerate(sections)
        ]
        total = starts[-1] + durations[-1] if sections else 0.0
        return timing, round(float(total), 3)
