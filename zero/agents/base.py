"""The agent contract.

Agents do not talk to each other. The workflow engine hands an agent a
:class:`TaskMessage` containing its own parameters plus the structured outputs
of the tasks it declared as dependencies, and receives an
:class:`AgentResult` back. That keeps the graph explicit and replayable.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


@dataclass
class TaskMessage:
    """Everything one agent invocation is allowed to see."""

    workflow_id: str
    task_id: str
    task_key: str
    agent: str
    action: str
    request: str
    project_id: str
    params: dict[str, Any] = field(default_factory=dict)
    upstream: dict[str, dict[str, Any]] = field(default_factory=dict)
    options: dict[str, Any] = field(default_factory=dict)

    def dep(self, key: str) -> dict[str, Any]:
        """Output of a declared dependency, or an empty dict."""
        return self.upstream.get(key) or {}

    def dep_field(self, key: str, fieldname: str, default: Any = None) -> Any:
        return (self.upstream.get(key) or {}).get(fieldname, default)


@dataclass
class AgentResult:
    output: dict[str, Any] = field(default_factory=dict)
    summary: str = ""
    warnings: list[str] = field(default_factory=list)
    artifacts: list[dict[str, Any]] = field(default_factory=list)

    def artifact(self, kind: str, path: Path | str, label: str = "", **extra: Any) -> None:
        entry = {"kind": kind, "path": str(path), "label": label or Path(str(path)).name}
        entry.update(extra)
        self.artifacts.append(entry)


@dataclass
class AgentContext:
    """Services an agent may use, injected by the engine."""

    config: Any
    db: Any
    projects: Any
    assets: Any
    providers: Any
    studios: Any
    workflow_id: str = ""
    project_id: str = ""
    task_id: str = ""
    log: Callable[[str, str], None] = lambda message, level="info": None
    progress: Callable[[float, str], None] = lambda value, stage="": None
    is_cancelled: Callable[[], bool] = lambda: False

    def studio(self, name: str) -> Any:
        return self.studios.get(name)

    def require_project(self) -> Any:
        return self.projects.get(self.project_id)

    def project_dir(self) -> Path:
        return Path(self.require_project().root)

    def check_cancel(self) -> None:
        if self.is_cancelled():
            from ..errors import Cancelled

            raise Cancelled("cancelled by user")


class Agent(ABC):
    """Base class for the thirteen specialist agents."""

    name: str = "agent"
    title: str = "Agent"
    description: str = ""
    action: str = "run"
    capabilities: tuple[str, ...] = ()
    default_max_attempts: int = 2

    @abstractmethod
    def run(self, msg: TaskMessage, ctx: AgentContext) -> AgentResult:
        """Produce a structured result. Raise AgentError on failure."""

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "action": self.action,
            "capabilities": list(self.capabilities),
            "max_attempts": self.default_max_attempts,
        }
