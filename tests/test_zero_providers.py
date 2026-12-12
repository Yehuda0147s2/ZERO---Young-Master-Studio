"""Provider manager tests: offline refusal, health shape, routing."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from zero.core.config import ZeroConfig
from zero.errors import ProviderUnavailable
from zero.providers import ZeroModelManager
from zero.providers.base import Capability, OfflineProvider, OllamaProvider


class FakeProvider:
    id = "fake"
    capabilities = {"text", "structured"}
    def __init__(self, text="hi"):
        self._text = text
    def status(self):
        from zero.providers.base import ProviderStatus
        return ProviderStatus(available=True, detail="fake ok", local=True)
    def generate_text(self, prompt, *, system="", max_tokens=800):
        return self._text
    def describe(self):
        return {"id": self.id, "capabilities": sorted(self.capabilities),
                "available": True, "detail": "fake ok"}


class TestProviderManager(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = ZeroConfig.load(Path(self.tmp.name)).ensure_dirs()
        self.mgr = ZeroModelManager(self.config)

    def tearDown(self):
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def test_health_shape(self):
        h = self.mgr.health()
        self.assertIn("providers", h)
        self.assertIn("defaults", h)
        ids = [p["id"] for p in h["providers"]]
        self.assertIn("offline", ids)

    def test_offline_registered(self):
        p = self.mgr.get("offline")
        self.assertIsNotNone(p)
        self.assertIsInstance(p, OfflineProvider)

    def test_generate_text_refuses_when_offline_only(self):
        # No real model present => offline refuses to fabricate
        from zero.providers.base import Capability
        try:
            result = self.mgr.generate_text("hello?", capability=Capability.TEXT)
            # If a real provider IS available in the environment, text may succeed.
            # The offline provider alone must never fabricate.
            if result.get("provider") == "offline":
                self.fail("offline provider fabricated text")
        except ProviderUnavailable:
            pass  # expected when no model is installed

    def test_select_without_model(self):
        # select("text") should raise if nothing available, or return a real provider.
        try:
            p = self.mgr.select(Capability.TEXT)
            self.assertNotEqual(p.id, "offline")
        except ProviderUnavailable:
            pass

    def test_register_extra_and_route(self):
        fake = FakeProvider("fake-response")
        self.mgr.register(fake)
        # Route deterministically to the fake regardless of registration order.
        self.config.set("provider.text", "fake")
        result = self.mgr.generate_text("ping", capability=Capability.TEXT)
        self.assertEqual(result["text"], "fake-response")
        self.assertEqual(result["provider"], "fake")

    def test_offline_text_raises(self):
        p = OfflineProvider()
        with self.assertRaises(ProviderUnavailable):
            p.generate_text("hello")


class TestOfflineProvider(unittest.TestCase):
    def test_status(self):
        p = OfflineProvider()
        st = p.status()
        self.assertTrue(st.available)
        self.assertIn("template", st.detail.lower())

    def test_structured_capability(self):
        p = OfflineProvider()
        self.assertIn(Capability.STRUCTURED, p.capabilities)


class TestCapabilityConstants(unittest.TestCase):
    def test_capabilities_exist(self):
        for name in ("TEXT", "STRUCTURED", "TTS", "STT", "IMAGE"):
            self.assertTrue(hasattr(Capability, name))


if __name__ == "__main__":
    unittest.main()
