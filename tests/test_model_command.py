"""Tests for model commands and privacy guard wiring in the daemon.

Covers:
- model show / list / set commands
- model field on all responses
- sensitivity warning for cloud models
- force_local bypass
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from gary.daemon import GaryDaemon
from gary.ipc import Request, Response
from gary.privacy import SensitivityResult


# ── Fixtures ──────────────────────────────────────────────────────────────


@pytest.fixture
async def daemon(tmp_gary_dir, mock_keychain):
    """Create a daemon with mocked LLM, started and ready."""
    sock_dir = tempfile.mkdtemp(prefix="gary")
    tmp_socket = str(Path(sock_dir) / "g.sock")

    with (
        patch("gary.daemon.GARY_DIR", tmp_gary_dir),
        patch("gary.daemon.SOCKET_PATH", tmp_socket),
    ):
        d = GaryDaemon()
        d.llm._post = AsyncMock(return_value={"response": json.dumps({"skill": "note", "confidence": 0.9})})
        await d.start()
        try:
            yield d
        finally:
            await d.ipc.stop()
            if d._conn is not None:
                await d._conn.close()
                d._conn = None
            import shutil
            shutil.rmtree(sock_dir, ignore_errors=True)


# ── TestModelShow ─────────────────────────────────────────────────────────


class TestModelShow:
    async def test_default_model_is_ollama(self, daemon):
        resp = await daemon.handle_request(Request(type="command", command="model"))
        assert resp.status == "ok"
        assert "ollama" in resp.message
        assert "local" in resp.message

    async def test_model_field_in_response(self, daemon):
        resp = await daemon.handle_request(Request(type="command", command="model"))
        assert resp.model == "ollama"


# ── TestModelSwitch ───────────────────────────────────────────────────────


class TestModelSwitch:
    async def test_switch_to_unknown_fails(self, daemon):
        resp = await daemon.handle_request(
            Request(type="command", command="model_set", args={"name": "nonexistent"})
        )
        assert resp.status == "error"
        assert "Unknown model" in resp.message

    async def test_switch_persists_in_config(self, daemon):
        """Switching to a provider that is_available returns True persists the name."""
        from gary.providers import PROVIDERS
        from gary.providers.base import BaseLLMProvider

        # Create a fake cloud provider and register it temporarily
        class FakeCloudProvider(BaseLLMProvider):
            name = "fakecloud"
            is_local = False

            async def is_available(self) -> bool:
                return True

            async def classify(self, text: str, skills: list[str]) -> dict:
                return {"skill": "note", "confidence": 0.9}

            async def extract(self, text: str, prompt: str) -> dict:
                return {"data": {}, "success": False}

            async def query(self, question: str, context: str) -> str:
                return ""

        PROVIDERS["fakecloud"] = FakeCloudProvider
        try:
            resp = await daemon.handle_request(
                Request(type="command", command="model_set", args={"name": "fakecloud"})
            )
            assert resp.status == "ok"
            assert "fakecloud" in resp.message
            assert daemon._active_model_name == "fakecloud"
            assert daemon._active_provider_is_cloud is True

            # Check config was persisted
            from gary.db import get_config
            saved = await get_config(daemon._conn, "active_model")
            assert saved == "fakecloud"
        finally:
            del PROVIDERS["fakecloud"]
            # Reset daemon back to ollama
            daemon._active_model_name = "ollama"
            daemon._active_provider_is_cloud = False

    async def test_switch_to_unavailable_provider_fails(self, daemon):
        """Switching to a provider that returns is_available=False gives an error."""
        from gary.providers import PROVIDERS
        from gary.providers.base import BaseLLMProvider

        class UnavailableProvider(BaseLLMProvider):
            name = "unavail"
            is_local = True

            async def is_available(self) -> bool:
                return False

            async def classify(self, text: str, skills: list[str]) -> dict:
                return {"skill": "note", "confidence": 0.5}

            async def extract(self, text: str, prompt: str) -> dict:
                return {"data": {}, "success": False}

            async def query(self, question: str, context: str) -> str:
                return ""

        PROVIDERS["unavail"] = UnavailableProvider
        try:
            resp = await daemon.handle_request(
                Request(type="command", command="model_set", args={"name": "unavail"})
            )
            assert resp.status == "error"
            assert "not available" in resp.message.lower()
        finally:
            del PROVIDERS["unavail"]


# ── TestModelList ─────────────────────────────────────────────────────────


class TestModelList:
    async def test_list_shows_providers(self, daemon):
        resp = await daemon.handle_request(Request(type="command", command="model_list"))
        assert resp.status == "ok"
        assert "ollama" in resp.message
        assert "local" in resp.message

    async def test_list_marks_active_provider(self, daemon):
        resp = await daemon.handle_request(Request(type="command", command="model_list"))
        assert "← active" in resp.message

    async def test_list_model_field_set(self, daemon):
        resp = await daemon.handle_request(Request(type="command", command="model_list"))
        assert resp.model == daemon._active_model_name


# ── TestResponseModelField ────────────────────────────────────────────────


class TestResponseModelField:
    async def test_input_response_has_model(self, daemon):
        # Mock LLM: classify as note, then tag suggestion returns empty
        daemon.llm._post = AsyncMock(side_effect=[
            {"response": json.dumps({"skill": "note", "confidence": 0.9})},
            {"response": json.dumps([])},
        ])
        resp = await daemon.handle_request(Request(type="input", text="my pharmacy is CVS"))
        assert resp.model is not None
        assert resp.model == "ollama"

    async def test_find_response_has_model(self, daemon):
        daemon.llm._post = AsyncMock(return_value={"response": "Nothing found."})
        resp = await daemon.handle_request(Request(type="find", text="do I have any prescriptions"))
        assert resp.model is not None
        assert resp.model == "ollama"

    async def test_list_response_has_model(self, daemon):
        resp = await daemon.handle_request(Request(type="list"))
        assert resp.model is not None
        assert resp.model == "ollama"

    async def test_command_response_has_model(self, daemon):
        resp = await daemon.handle_request(Request(type="command", command="status"))
        assert resp.model is not None


# ── TestSensitivityWarning ────────────────────────────────────────────────


class TestSensitivityWarning:
    async def test_local_model_skips_sensitivity_check(self, daemon):
        """With a local provider, no sensitivity check is performed."""
        assert daemon._active_provider_is_cloud is False

        check_called = False

        async def mock_check_input(text):
            nonlocal check_called
            check_called = True
            return SensitivityResult(is_sensitive=False, reason=None, source="input_check", max_level=0)

        daemon._privacy_guard.check_input = mock_check_input

        daemon.llm._post = AsyncMock(side_effect=[
            {"response": json.dumps({"skill": "note", "confidence": 0.9})},
            {"response": json.dumps([])},
        ])
        resp = await daemon.handle_request(Request(type="input", text="my pharmacy is CVS"))
        assert resp.status in ("ok", "confirm")
        assert check_called is False

    async def test_cloud_model_sensitive_input_warns(self, daemon):
        """With a cloud provider, sensitive input triggers a warning response."""
        daemon._active_model_name = "gemini"
        daemon._active_provider_is_cloud = True

        sensitive_result = SensitivityResult(
            is_sensitive=True,
            reason="contains financial info",
            source="input_check",
            max_level=4,
        )
        daemon._privacy_guard.check_input = AsyncMock(return_value=sensitive_result)
        daemon._privacy_guard.log_audit = AsyncMock()

        resp = await daemon.handle_request(
            Request(type="input", text="my bank account number is 1234567890")
        )

        assert resp.status == "sensitive_warning"
        assert "sensitive" in resp.message.lower() or "gemini" in resp.message
        assert resp.model == "gemini"
        daemon._privacy_guard.log_audit.assert_called_once()

        # Reset
        daemon._active_model_name = "ollama"
        daemon._active_provider_is_cloud = False

    async def test_cloud_model_non_sensitive_input_proceeds(self, daemon):
        """With a cloud provider, non-sensitive input proceeds normally."""
        daemon._active_model_name = "gemini"
        daemon._active_provider_is_cloud = True

        non_sensitive_result = SensitivityResult(
            is_sensitive=False,
            reason=None,
            source="input_check",
            max_level=1,
        )
        daemon._privacy_guard.check_input = AsyncMock(return_value=non_sensitive_result)

        daemon.llm._post = AsyncMock(side_effect=[
            {"response": json.dumps({"skill": "note", "confidence": 0.9})},
            {"response": json.dumps([])},
        ])
        resp = await daemon.handle_request(Request(type="input", text="reminder to call the dentist"))
        assert resp.status in ("ok", "confirm")

        # Reset
        daemon._active_model_name = "ollama"
        daemon._active_provider_is_cloud = False

    async def test_no_local_provider_for_check_raises_warning(self, daemon):
        """When no local provider exists for the sensitivity check, return a warning."""
        daemon._active_model_name = "gemini"
        daemon._active_provider_is_cloud = True

        daemon._privacy_guard.check_input = AsyncMock(
            side_effect=RuntimeError("No local LLM provider available")
        )

        resp = await daemon.handle_request(
            Request(type="input", text="my credit card number is 4111111111111111")
        )

        assert resp.status == "sensitive_warning"
        assert "unavailable" in resp.message.lower() or "no local" in resp.message.lower()
        assert resp.model == "gemini"

        # Reset
        daemon._active_model_name = "ollama"
        daemon._active_provider_is_cloud = False

    async def test_force_local_bypasses_cloud_sensitivity_check(self, daemon):
        """force_local=True skips the sensitivity check even with a cloud model active."""
        daemon._active_model_name = "gemini"
        daemon._active_provider_is_cloud = True

        check_called = False

        async def mock_check_input(text):
            nonlocal check_called
            check_called = True
            return SensitivityResult(is_sensitive=True, reason="financial", source="input_check", max_level=4)

        daemon._privacy_guard.check_input = mock_check_input

        # With force_local, the daemon temporarily switches to local — mock the swap
        from gary.providers.ollama import OllamaProvider
        local_provider = MagicMock(spec=OllamaProvider)
        local_provider.is_local = True
        daemon._get_first_local_provider = MagicMock(return_value=local_provider)

        daemon.llm._post = AsyncMock(side_effect=[
            {"response": json.dumps({"skill": "note", "confidence": 0.9})},
            {"response": json.dumps([])},
        ])
        resp = await daemon.handle_request(
            Request(type="input", text="my salary is 100000", force_local=True)
        )

        # Sensitivity check should be skipped
        assert check_called is False
        assert resp.status in ("ok", "confirm")

        # Reset
        daemon._active_model_name = "ollama"
        daemon._active_provider_is_cloud = False


# ── TestEndToEnd ──────────────────────────────────────────────────────────


class TestEndToEnd:
    async def test_full_flow_local_to_cloud_and_back(self, daemon):
        """Full round-trip: start on ollama, switch to cloud, trigger sensitivity
        warning, bypass with force_local, then switch back to ollama."""
        from gary.providers import PROVIDERS
        from gary.providers.base import BaseLLMProvider

        # 1. Start on ollama — verify via model command
        resp = await daemon.handle_request(Request(type="command", command="model"))
        assert resp.status == "ok"
        assert "ollama" in resp.message
        assert "local" in resp.message

        # 2. Register a mock cloud provider
        class MockCloudProvider(BaseLLMProvider):
            name = "mockcloud"
            is_local = False

            async def is_available(self) -> bool:
                return True

            async def classify(self, text: str, skills: list[str]) -> dict:
                return {"skill": "note", "confidence": 0.9}

            async def extract(self, text: str, prompt: str) -> dict:
                return {"data": {}, "success": False}

            async def query(self, question: str, context: str) -> str:
                return ""

        PROVIDERS["mockcloud"] = MockCloudProvider
        try:
            # 3. Switch to mock cloud provider
            resp = await daemon.handle_request(
                Request(type="command", command="model_set", args={"name": "mockcloud"})
            )
            assert resp.status == "ok"
            assert daemon._active_provider_is_cloud is True

            # 4. Mock privacy guard to return sensitive result
            sensitive_result = SensitivityResult(
                is_sensitive=True,
                reason="contains financial info",
                source="input_check",
                max_level=4,
            )
            daemon._privacy_guard.check_input = AsyncMock(return_value=sensitive_result)
            daemon._privacy_guard.log_audit = AsyncMock()

            sensitive_text = "my bank account number is 9876543210"

            # 5. Verify response is sensitive_warning
            resp = await daemon.handle_request(
                Request(type="input", text=sensitive_text)
            )
            assert resp.status == "sensitive_warning"
            assert resp.model == "mockcloud"

            # 6. Send same input with force_local=True — should process normally
            from gary.providers.ollama import OllamaProvider
            local_provider = MagicMock(spec=OllamaProvider)
            local_provider.is_local = True
            daemon._get_first_local_provider = MagicMock(return_value=local_provider)

            daemon.llm._post = AsyncMock(side_effect=[
                {"response": json.dumps({"skill": "note", "confidence": 0.9})},
                {"response": json.dumps([])},
            ])
            resp = await daemon.handle_request(
                Request(type="input", text=sensitive_text, force_local=True)
            )
            assert resp.status in ("ok", "confirm")

            # 7. Switch back to ollama — verify no longer cloud
            resp = await daemon.handle_request(
                Request(type="command", command="model_set", args={"name": "ollama"})
            )
            assert resp.status == "ok"
            assert daemon._active_provider_is_cloud is False
            assert daemon._active_model_name == "ollama"

        finally:
            # 8. Clean up: remove mock provider from PROVIDERS
            PROVIDERS.pop("mockcloud", None)
            # Ensure daemon is back on ollama
            daemon._active_model_name = "ollama"
            daemon._active_provider_is_cloud = False

    async def test_audit_trail_recorded(self, daemon):
        """Verify that log_audit() writes a row to the privacy_audit table."""
        from gary.db import execute

        sensitivity = SensitivityResult(
            is_sensitive=True,
            reason="contains health info",
            source="input_check",
            max_level=4,
        )

        await daemon._privacy_guard.log_audit(
            action="query",
            provider="mockcloud",
            sensitivity=sensitivity,
            user_decision="cancelled",
        )

        rows = await execute(
            daemon._conn,
            "SELECT action, provider, sensitivity_level, reason, user_decision FROM privacy_audit",
        )

        assert len(rows) >= 1
        row = rows[-1]  # most recently inserted
        assert row["action"] == "query"
        assert row["provider"] == "mockcloud"
        assert row["sensitivity_level"] == 4
        assert row["reason"] == "contains health info"
        assert row["user_decision"] == "cancelled"
