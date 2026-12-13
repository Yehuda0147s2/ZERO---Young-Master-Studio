"""Provider manager: discover, describe and route to available models."""

from __future__ import annotations

from typing import Any

from ..errors import ProviderUnavailable
from .base import (
    Capability,
    FasterWhisperProvider,
    LlamaCppProvider,
    OfflineProvider,
    OllamaProvider,
    OpenAICompatibleProvider,
    PiperProvider,
    Provider,
    WindowsSapiProvider,
)


class ZeroModelManager:
    """Detects providers and routes a request to the best available one.

    ``health()`` is deliberately cheap: every network probe has a short timeout
    so the web dashboard can call it on page load without hanging.
    """

    def __init__(self, config: Any, *, extra: list[Provider] | None = None) -> None:
        self.config = config
        self.providers: list[Provider] = []
        self.register(OfflineProvider())
        self.register(OllamaProvider(
            base_url=str(config.get("character_url", "http://127.0.0.1:11434")),
            model=str(config.get("ollama_model", "")),
        ))
        self.register(OpenAICompatibleProvider())
        self.register(LlamaCppProvider())
        self.register(WindowsSapiProvider())
        self.register(PiperProvider())
        self.register(FasterWhisperProvider())
        for provider in extra or []:
            self.register(provider)

    def register(self, provider: Provider) -> None:
        self.providers = [p for p in self.providers if p.id != provider.id]
        self.providers.append(provider)

    # ------------------------------------------------------------------ status
    def get(self, provider_id: str) -> Provider | None:
        return next((p for p in self.providers if p.id == provider_id), None)

    def health(self) -> dict[str, Any]:
        return {
            "providers": [p.describe() for p in self.providers],
            "defaults": {
                "text": self.config.get("provider.text", ""),
                "tts": self.config.get("provider.tts", ""),
                "stt": self.config.get("provider.stt", ""),
            },
        }

    def available(self, capability: str) -> list[Provider]:
        found = []
        for provider in self.providers:
            if capability not in provider.capabilities:
                continue
            try:
                if provider.status().available:
                    found.append(provider)
            except Exception:  # noqa: BLE001 - a broken adapter must not break the list
                continue
        return found

    def status_for(self, capability: str) -> dict[str, Any]:
        return {
            "capability": capability,
            "available": [p.id for p in self.available(capability)],
            "providers": [
                {**p.describe(), "selected": False}
                for p in self.providers if capability in p.capabilities
            ],
        }

    # ------------------------------------------------------------------ routing
    def select(self, capability: str) -> Provider:
        preferred = str(self.config.get(f"provider.{capability}", "") or "")
        if preferred:
            provider = self.get(preferred)
            if provider and capability in provider.capabilities and provider.status().available:
                return provider
        for provider in self.available(capability):
            if provider.id == "offline" and capability != Capability.STRUCTURED:
                continue
            return provider
        raise ProviderUnavailable(
            f"no available provider offers {capability!r}. "
            "Check `studio.py providers --capability "
            f"{capability}` for what is installed on this machine."
        )

    def generate_text(
        self, prompt: str, *, system: str = "", capability: str = Capability.TEXT,
        max_tokens: int = 800, allow_offline: bool = False,
    ) -> dict[str, Any]:
        """Return ``{text, provider, detail}`` or raise ProviderUnavailable."""
        try:
            provider = self.select(capability)
        except ProviderUnavailable:
            if not allow_offline:
                raise
            return {"text": "", "provider": "offline", "detail": "no language model available"}
        if provider.id == "offline":
            raise ProviderUnavailable(
                "no language model is installed; ZERO will not fabricate text"
            )
        text = provider.generate_text(prompt, system=system, max_tokens=max_tokens)
        return {"text": text, "provider": provider.id, "detail": provider.status().detail}

    def transcribe(self, audio_path: Any) -> dict[str, Any]:
        provider = self.select(Capability.STT)
        return provider.transcribe(audio_path)

    def synthesize(
        self, text: str, out_path: Any, *, voice: str = "", rate: int | None = None,
    ) -> Any:
        provider = self.select(Capability.TTS)
        if voice and hasattr(provider, "voice"):
            provider.voice = voice
            provider._status_cache = None  # voice validity is part of status
        if rate is not None and hasattr(provider, "rate"):
            provider.rate = max(-10, min(10, int(rate)))
        return provider.synthesize_speech(text, out_path)

    def describe_all(self) -> list[dict[str, Any]]:
        return [p.describe() for p in self.providers]
