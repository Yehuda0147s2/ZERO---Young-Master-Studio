"""The thirteen studios, wired to real implementations."""

from __future__ import annotations

from typing import Any

from .animation_studio import AnimationStudio
from .architecture_studio import ArchitectureStudio
from .assets_studio import AssetStudio
from .base import Studio, StudioRegistry
from .character_studio import CharacterStudio
from .education_studio import EducationStudio
from .music_studio import MusicStudio
from .publish_studio import PublishStudio
from .quality_studio import QualityStudio
from .story_studio import StoryStudio
from .subtitle_studio import SubtitleStudio
from .thumbnail_studio import ThumbnailStudio
from .timeline_studio import TimelineStudio
from .video_studio import VideoStudio

__all__ = [
    "AnimationStudio",
    "ArchitectureStudio",
    "AssetStudio",
    "CharacterStudio",
    "EducationStudio",
    "MusicStudio",
    "PublishStudio",
    "QualityStudio",
    "StoryStudio",
    "Studio",
    "StudioRegistry",
    "SubtitleStudio",
    "ThumbnailStudio",
    "TimelineStudio",
    "VideoStudio",
    "build_registry",
]


def build_registry(
    *,
    projects: Any,
    assets: Any,
    config: Any,
    providers: Any,
) -> StudioRegistry:
    """Instantiate all thirteen studios with their dependencies."""
    return StudioRegistry(
        [
            AssetStudio(assets, projects),
            TimelineStudio(projects, assets),
            StoryStudio(projects, providers),
            CharacterStudio(projects, config),
            AnimationStudio(projects),
            VideoStudio(projects, assets),
            MusicStudio(projects),
            EducationStudio(projects),
            ArchitectureStudio(projects),
            ThumbnailStudio(projects),
            SubtitleStudio(projects, providers),
            PublishStudio(projects),
            QualityStudio(projects),
        ]
    )
