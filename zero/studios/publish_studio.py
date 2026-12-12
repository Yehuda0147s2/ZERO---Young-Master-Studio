"""Publishing Studio — drafts only, by construction.

There is no upload code path in this module. It cannot publish, and it will
refuse to mark a deliverable as published without an explicit human approval
recorded in the workflow engine.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..errors import ApprovalRequired, ValidationError
from .base import Studio

REQUIRED_RIGHTS = {
    "owned",
    "licensed",
    "creative_commons",
    "public_domain",
    "permission",
    "synthetic",
}


class PublishStudio(Studio):
    def __init__(self, projects: Any) -> None:
        super().__init__(
            id="publish",
            title="Publishing Studio",
            description="Creates draft upload packages with rights, attribution and captions.",
            capabilities=("draft", "rights_checklist", "attribution"),
            tools=("json",),
            notes="Draft only. No network upload code exists in ZERO 2.0.",
        )
        self.projects = projects

    def draft(
        self,
        project_id: str,
        *,
        title: str,
        video: str,
        description: str = "",
        hashtags: list[str] | None = None,
        rights: str = "",
        attribution: str = "",
        platforms: list[str] | None = None,
    ) -> dict[str, Any]:
        if not title.strip():
            raise ValidationError("a draft title is required")
        if rights not in REQUIRED_RIGHTS:
            raise ValidationError(
                f"rights must be one of {sorted(REQUIRED_RIGHTS)}; got {rights!r}"
            )
        if not Path(video).is_file():
            raise ValidationError(f"video not found: {video}")

        tags = [tag if tag.startswith("#") else f"#{tag}" for tag in (hashtags or []) if tag.strip()]
        package = {
            "status": "draft",
            "auto_publish": False,
            "requires_human_approval": True,
            "project_id": project_id,
            "title": title.strip(),
            "description": description.strip(),
            "hashtags": tags,
            "video": str(video),
            "rights": rights,
            "attribution": attribution,
            "platforms": list(platforms or []),
            "checklist": [
                "Confirm every claim in the description is true.",
                "Confirm the rights field matches the actual footage.",
                "Keep attribution and licence with any distributed edit.",
                "Watch the exported file start to finish before uploading.",
            ],
            "brand": "ZERO — Young Master 3D Studio",
            "credit": "Created under YoungKush Studio M.A.",
        }
        out_dir = Path(self.projects.get(project_id).root) / "publish"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / "draft.json"
        path.write_text(json.dumps(package, indent=2) + "\n", encoding="utf-8")
        return {"draft": str(path), **package}

    def mark_ready(self, project_id: str, *, approved: bool = False) -> dict[str, Any]:
        """Record human approval. Never publishes; only flips a local flag."""
        if not approved:
            raise ApprovalRequired("publishing requires explicit human approval")
        path = Path(self.projects.get(project_id).root) / "publish" / "draft.json"
        if not path.is_file():
            raise ValidationError("create a draft before approving it")
        package = json.loads(path.read_text(encoding="utf-8"))
        package["status"] = "approved_for_manual_upload"
        package["auto_publish"] = False
        path.write_text(json.dumps(package, indent=2) + "\n", encoding="utf-8")
        return {"draft": str(path), **package}
