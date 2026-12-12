"""Exception hierarchy for the ZERO platform.

Everything the platform raises on purpose derives from :class:`ZeroError` so the
CLI and the web API can turn it into a clean message instead of a traceback.
"""

from __future__ import annotations


class ZeroError(Exception):
    """Base class for expected, user-facing failures."""


class ConfigError(ZeroError):
    """Invalid or missing configuration."""


class ValidationError(ZeroError):
    """Input failed validation."""


class NotFound(ZeroError):
    """A project, task, workflow or asset does not exist."""


class ProviderUnavailable(ZeroError):
    """A model or media provider is not installed or not reachable."""


class Cancelled(ZeroError):
    """The user cancelled the workflow or task."""


class ApprovalRequired(ZeroError):
    """A task needs explicit human approval before it may run."""


class RepairError(ZeroError):
    """A quality check failed or an automatic repair could not be applied."""


class AgentError(ZeroError):
    """An agent failed to produce a usable result.

    ``recoverable`` tells the workflow engine whether a retry is worthwhile.
    A missing API key is not recoverable by retrying; a transient timeout is.
    """

    def __init__(self, message: str, *, recoverable: bool = False) -> None:
        super().__init__(message)
        self.recoverable = recoverable
