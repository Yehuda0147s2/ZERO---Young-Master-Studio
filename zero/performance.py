"""Performance budgets and timing report (Phase 15).

Times the cheap operator surfaces (database status, provider health,
studio describe, doctor, project/workflow lists) and one renderer
micro-benchmark, each against an explicit millisecond budget. The report
is informational: ``within_budgets`` and the slowest operation say whether
this machine is inside its own budgets right now; nothing is tuned or
mutated based on the result. (The Phase 15 renderer optimisation itself —
vectorised flat-shading pre-pass and flat-colour raster shortcut in
``zero/render3d.py`` — is verified pixel-identical by the character and
scripted tests.)
"""

from __future__ import annotations

import statistics
import time
from typing import Any, Callable

from .errors import ValidationError

BUDGETS_MS: dict[str, float] = {
    "database_status": 1000.0,
    "provider_status": 2000.0,
    "studio_status": 500.0,
    "doctor": 10000.0,
    "list_projects": 500.0,
    "list_workflows": 1000.0,
    "render_box_120x120": 2000.0,
}


def _validate_repeats(repeats: Any) -> int:
    if isinstance(repeats, bool) or not isinstance(repeats, int):
        raise ValidationError("repeats must be an integer")
    if not (1 <= repeats <= 10):
        raise ValidationError("repeats must be between 1 and 10")
    return repeats


class PerformanceReport:
    """Measure studio operations against BUDGETS_MS (injectable clock)."""

    def __init__(self, studio: Any = None, *, clock: Callable[[], float] | None = None) -> None:
        self.studio = studio
        self.clock = clock or time.perf_counter

    def measure(
        self,
        name: str,
        fn: Callable[[], Any],
        *,
        repeats: int = 3,
        budget_ms: float | None = None,
    ) -> dict[str, Any]:
        repeats = _validate_repeats(repeats)
        if budget_ms is not None and budget_ms < 0:
            raise ValidationError("budget_ms must not be negative")
        times: list[float] = []
        size: int | None = None
        for _ in range(repeats):
            start = self.clock()
            result = fn()
            times.append((self.clock() - start) * 1000.0)
            if size is None and isinstance(result, (list, dict, tuple, set)):
                size = len(result)
        median = round(float(statistics.median(times)), 3)
        return {
            "operation": name,
            "repeats": repeats,
            "median_ms": median,
            "min_ms": round(min(times), 3),
            "budget_ms": budget_ms,
            "ok": budget_ms is None or median <= budget_ms,
            "result_size": size,
        }

    def build(self, repeats: int = 3) -> dict[str, Any]:
        repeats = _validate_repeats(repeats)
        if self.studio is None:
            raise ValidationError("build requires a studio")
        studio = self.studio

        def render_box() -> Any:
            from .render3d import Renderer, box

            img = Renderer(120, 120).render(box((0, 0, 0), (1.2, 1.6, 1.2), (200, 60, 90)))
            return img.shape

        operations = [
            self.measure("database_status", studio.database_status,
                         repeats=repeats, budget_ms=BUDGETS_MS["database_status"]),
            self.measure("provider_status", studio.provider_status,
                         repeats=repeats, budget_ms=BUDGETS_MS["provider_status"]),
            self.measure("studio_status", studio.studio_status,
                         repeats=repeats, budget_ms=BUDGETS_MS["studio_status"]),
            self.measure("doctor", studio.doctor,
                         repeats=repeats, budget_ms=BUDGETS_MS["doctor"]),
            self.measure("list_projects", studio.list_projects,
                         repeats=repeats, budget_ms=BUDGETS_MS["list_projects"]),
            self.measure("list_workflows", lambda: studio.workflows(limit=50),
                         repeats=repeats, budget_ms=BUDGETS_MS["list_workflows"]),
            self.measure("render_box_120x120", lambda: render_box(),
                         repeats=repeats, budget_ms=BUDGETS_MS["render_box_120x120"]),
        ]
        slowest = max(operations, key=lambda op: op["median_ms"])["operation"]
        return {
            "repeats": repeats,
            "operations": operations,
            "within_budgets": all(op["ok"] for op in operations),
            "slowest": slowest,
            "total_median_ms": round(sum(op["median_ms"] for op in operations), 3),
        }
