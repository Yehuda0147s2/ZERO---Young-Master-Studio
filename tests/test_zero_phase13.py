"""Phase 13 regression tests: the Provider Registry.

Covers catalogue shape (all six capabilities), routing selection and gap
detection (offline-only structured counts as a gap), unknown capability /
provider errors, a stub-manager unit test with a fake provider, and
CLI/web surfaces. No network: statuses come from the real providers'
cheap health checks plus fakes.
"""
from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from zero.app import ZeroStudio
from zero.cli import main as cli_main
from zero.errors import NotFound, ValidationError
from zero.providers.base import Capability, Provider, ProviderStatus
from zero.providers.registry import CAPABILITIES, ProviderRegistry
from zero.web import create_app

_DATA_DIR_VARS = ("ZERO_DATA_DIR", "ZERO_DB_PATH", "ZERO_PROJECTS_DIR",
                  "ZERO_RENDERS_DIR", "ZERO_BACKUPS_DIR")


class _FakeProvider(Provider):
    def __init__(self, pid: str, caps: tuple[str, ...], available: bool = True):
        super().__init__(id=pid, label=pid, capabilities=caps)
        self._available = available

    def status(self) -> ProviderStatus:
        return ProviderStatus(self._available, "fake ready" if self._available else "fake down", True)


class _StubManager:
    def __init__(self, providers):
        self.providers = list(providers)

    def get(self, provider_id):
        return next((p for p in self.providers if p.id == provider_id), None)

    def health(self):
        return {"providers": [p.describe() for p in self.providers],
                "defaults": {"text": "", "tts": "", "stt": ""}}

    def available(self, capability):
        return [p for p in self.providers
                if capability in p.capabilities and p.status().available]

    def select(self, capability):
        found = self.available(capability)
        if not found:
            from zero.errors import ProviderUnavailable

            raise ProviderUnavailable(f"nothing for {capability}")
        return found[0]


class TestRegistryUnit(unittest.TestCase):
    def test_catalog_with_stub_manager(self):
        manager = _StubManager([
            _FakeProvider("offline", (Capability.STRUCTURED,), True),
            _FakeProvider("fake-tts", (Capability.TTS,), True),
            _FakeProvider("down-stt", (Capability.STT,), False),
        ])
        registry = ProviderRegistry(manager)
        catalog = registry.catalog()
        self.assertEqual(set(catalog["capabilities"]), set(CAPABILITIES))
        self.assertEqual(catalog["summary"]["total"], 3)
        self.assertEqual(catalog["summary"]["available"], 2)
        self.assertFalse(catalog["summary"]["offline_only"])
        gap_caps = {g["capability"] for g in catalog["gaps"]}
        self.assertIn(Capability.STRUCTURED, gap_caps)  # offline-only is a gap
        self.assertIn(Capability.STT, gap_caps)         # provider down
        self.assertNotIn(Capability.TTS, gap_caps)

    def test_routing_selection(self):
        manager = _StubManager([_FakeProvider("fake-tts", (Capability.TTS,), True)])
        view = ProviderRegistry(manager).routing(Capability.TTS)
        self.assertEqual(view["selected"], "fake-tts")
        self.assertFalse(view["gap"])
        self.assertEqual(view["detail"], "fake ready")

    def test_routing_no_provider(self):
        manager = _StubManager([])
        view = ProviderRegistry(manager).routing(Capability.IMAGE)
        self.assertIsNone(view["selected"])
        self.assertTrue(view["gap"])
        self.assertIn("nothing for", view["detail"])

    def test_unknown_capability_and_provider(self):
        registry = ProviderRegistry(_StubManager([]))
        with self.assertRaises(ValidationError):
            registry.routing("telepathy")
        with self.assertRaises(NotFound):
            registry.describe("nope")


class _EnvScrubTestCase(unittest.TestCase):
    def _scrub_env(self) -> None:
        self._saved_env = {k: os.environ.pop(k) for k in _DATA_DIR_VARS if k in os.environ}

    def _restore_env(self) -> None:
        os.environ.update(getattr(self, "_saved_env", {}))


class TestRegistryIntegration(_EnvScrubTestCase):
    def setUp(self):
        self._scrub_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.root_path = Path(self.tmp.name)
        self.studio = ZeroStudio.open(self.root_path)
        # Isolate from any ambient local Ollama server: the catalog-shape
        # test pins the no-language-model honesty case, which must hold on
        # machines with and without a running Ollama (CI has none).
        ollama = self.studio.providers.get("ollama")
        if ollama is not None:
            ollama.base_url = "http://127.0.0.1:9"

    def tearDown(self):
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass
        self._restore_env()

    def test_real_catalog_shape(self):
        catalog = self.studio.provider_registry()
        ids = {p["id"] for p in catalog["providers"]}
        self.assertIn("offline", ids)
        self.assertEqual(set(catalog["capabilities"]), set(CAPABILITIES))
        for cap, view in catalog["capabilities"].items():
            self.assertIn("available", view)
            self.assertIn("selected", view)
            self.assertIn("offering", view)
        # With (almost certainly) no language model installed, structured
        # routing must be honest: offline selected or a gap reported.
        structured = self.studio.provider_routing(Capability.STRUCTURED)
        self.assertTrue(structured["gap"] or structured["selected"] != "offline")

    def test_web_endpoints(self):
        client = create_app(self.studio, api_token="").test_client()
        ok = client.get("/api/providers/registry")
        self.assertEqual(ok.status_code, 200)
        self.assertIn("providers", ok.get_json())
        routing = client.get("/api/providers/registry/tts")
        self.assertEqual(routing.status_code, 200)
        self.assertEqual(routing.get_json()["capability"], "tts")
        self.assertEqual(client.get(
            "/api/providers/registry/telepathy").status_code, 400)

    def _run_main(self, argv):
        out = io.StringIO()
        with mock.patch("zero.cli._open",
                        side_effect=lambda: ZeroStudio.open(self.root_path)), \
                contextlib.redirect_stdout(out):
            code = cli_main(argv)
        return code, out.getvalue()

    def test_cli_registry(self):
        self.studio.close()
        code, out = self._run_main(["provider-registry"])
        self.assertEqual(code, 0)
        self.assertIn('"capabilities"', out)
        code, out = self._run_main(
            ["provider-registry", "--capability", "tts"])
        self.assertEqual(code, 0)
        self.assertIn('"capability": "tts"', out)
        self.studio = ZeroStudio.open(self.root_path)


if __name__ == "__main__":
    unittest.main()
