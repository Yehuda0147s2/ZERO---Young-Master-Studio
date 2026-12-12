"""Plain-terminal automation dashboard."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable


@dataclass
class DashboardState:
    environment: str = "PENDING"
    dependencies: str = "PENDING"
    sources: int = 0
    downloads_done: int = 0
    processed_done: int = 0
    compilation: str = "PENDING"
    phase: str = ""
    progress: float | None = None
    notes: list[str] = field(default_factory=list)

    def note(self, text: str) -> None:
        self.notes.append(text)
        del self.notes[:-8]


def render(state: DashboardState) -> str:
    lines = [
        "[ZERO AUTOMATION]",
        "",
        f"Environment: {state.environment}",
        f"Dependencies: {state.dependencies}",
        f"Sources: {state.sources}",
        f"Downloads: {state.downloads_done}/{state.sources}",
        f"Processed: {state.processed_done}/{state.sources}",
        f"Compilation: {state.compilation}",
    ]
    if state.phase:
        suffix = ""
        if state.progress is not None:
            suffix = f"  [{max(0.0, min(100.0, state.progress)):5.1f}%]"
        lines.append(f"Phase: {state.phase}{suffix}")
    if state.notes:
        lines.append("")
        lines.extend(f"  - {note}" for note in state.notes)
    return "\n".join(lines)


def print_dashboard(state: DashboardState, *, stream=None) -> None:
    import sys

    target = stream or sys.stdout
    print(render(state), file=target, flush=True)
