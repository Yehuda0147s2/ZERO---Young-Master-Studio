"""Configuration for the ZERO platform.

The platform keeps its own config (``zero.config.json``) separate from the
vintage ``config.yaml`` that the FFmpeg pipeline reads, so upgrading does not
break existing renders. Every field can be overridden with a ``ZERO_*``
environment variable.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import ConfigError

CONFIG_FILENAME = "zero.config.json"


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass
class ZeroConfig:
    """Resolved platform configuration.

    ``root`` is the ZERO project directory (the one holding ``main.py``).
    ``data_dir`` holds the database, projects and renders; it can live outside
    the repository so large media never lands in version control.
    """

    root: Path
    data_dir: Path
    projects_dir: Path
    renders_dir: Path
    backups_dir: Path
    models_dir: Path
    logs_dir: Path
    db_path: Path
    options: dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------------ load
    @classmethod
    def load(cls, root: Path | str | None = None) -> "ZeroConfig":
        root_path = Path(root or Path(__file__).resolve().parents[2]).resolve()
        config_path = root_path / CONFIG_FILENAME
        raw: dict[str, Any] = {}
        if config_path.is_file():
            try:
                raw = json.loads(config_path.read_text(encoding="utf-8"))
            except ValueError as exc:
                raise ConfigError(f"{config_path} is not valid JSON: {exc}") from exc

        data_dir = Path(
            _env(
                "ZERO_DATA_DIR",
                str(raw.get("data_dir") or (root_path / "studio_data")),
            )
        ).resolve()
        options = dict(raw.get("options") or {})
        options.setdefault("max_workers", 2)
        options.setdefault("default_max_attempts", 2)
        options.setdefault("allow_network", False)
        options.setdefault("approval_before_publish", True)
        options.setdefault("render_width", 1080)
        options.setdefault("render_height", 1920)
        options.setdefault("render_fps", 24)
        options.setdefault("character_url", "http://127.0.0.1:11434")
        options.setdefault("host", "127.0.0.1")
        options.setdefault("port", 8420)

        return cls(
            root=root_path,
            data_dir=data_dir,
            projects_dir=Path(_env("ZERO_PROJECTS_DIR", str(data_dir / "projects"))),
            renders_dir=Path(_env("ZERO_RENDERS_DIR", str(data_dir / "renders"))),
            backups_dir=Path(_env("ZERO_BACKUPS_DIR", str(data_dir / "backups"))),
            models_dir=Path(_env("ZERO_MODELS_DIR", str(root_path / "models"))),
            logs_dir=Path(_env("ZERO_LOGS_DIR", str(root_path / "logs"))),
            db_path=Path(_env("ZERO_DB_PATH", str(data_dir / "zero.db"))),
            options=options,
        )

    # ------------------------------------------------------------------ access
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.options
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = self.options
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value

    # ------------------------------------------------------------------ setup
    def ensure_dirs(self) -> "ZeroConfig":
        for path in (
            self.data_dir,
            self.projects_dir,
            self.renders_dir,
            self.backups_dir,
            self.models_dir,
            self.logs_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)
        return self

    def save(self) -> Path:
        target = self.root / CONFIG_FILENAME
        payload = {"data_dir": str(self.data_dir), "options": self.options}
        target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return target

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": str(self.root),
            "data_dir": str(self.data_dir),
            "projects_dir": str(self.projects_dir),
            "renders_dir": str(self.renders_dir),
            "backups_dir": str(self.backups_dir),
            "models_dir": str(self.models_dir),
            "db_path": str(self.db_path),
            "options": self.options,
        }
