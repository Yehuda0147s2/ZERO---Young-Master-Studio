"""Provider adapters and the model manager."""

from __future__ import annotations

from .base import (
    Capability,
    FasterWhisperProvider,
    LlamaCppProvider,
    OfflineProvider,
    OllamaProvider,
    OpenAICompatibleProvider,
    PiperProvider,
    Provider,
    ProviderStatus,
    WindowsSapiProvider,
)
from .manager import ZeroModelManager

__all__ = [
    "Capability",
    "FasterWhisperProvider",
    "LlamaCppProvider",
    "OfflineProvider",
    "OllamaProvider",
    "OpenAICompatibleProvider",
    "PiperProvider",
    "Provider",
    "ProviderStatus",
    "WindowsSapiProvider",
    "ZeroModelManager",
]
