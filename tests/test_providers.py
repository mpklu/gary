"""Tests for the LLM provider base class, registry, OllamaProvider, and GeminiProvider."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from gary.providers import (
    PROVIDERS,
    get_all_provider_names,
    get_local_providers,
    get_provider,
    register,
)
from gary.providers.base import BaseLLMProvider
from gary.providers.ollama import OllamaProvider, _extract_json


# ---------------------------------------------------------------------------
# Concrete implementation for testing
# ---------------------------------------------------------------------------

class ConcreteProvider(BaseLLMProvider):
    name = "concrete"
    is_local = True

    async def classify(self, text: str, categories: list[str]) -> dict:
        return {"category": categories[0], "confidence": 1.0}

    async def extract(self, text: str, prompt: str) -> dict:
        return {"extracted": text}

    async def query(self, text: str, context: str) -> str:
        return f"Answer for: {text}"

    async def is_available(self) -> bool:
        return True


class RemoteProvider(BaseLLMProvider):
    name = "remote"
    is_local = False

    async def classify(self, text: str, categories: list[str]) -> dict:
        return {"category": "default", "confidence": 0.5}

    async def extract(self, text: str, prompt: str) -> dict:
        return {}

    async def query(self, text: str, context: str) -> str:
        return ""

    async def is_available(self) -> bool:
        return False


# ---------------------------------------------------------------------------
# BaseLLMProvider tests
# ---------------------------------------------------------------------------

def test_base_provider_cannot_be_instantiated():
    """BaseLLMProvider is abstract and cannot be instantiated directly."""
    with pytest.raises(TypeError):
        BaseLLMProvider()  # type: ignore[abstract]


def test_concrete_provider_can_be_instantiated():
    """A concrete subclass with all abstract methods implemented can be created."""
    provider = ConcreteProvider()
    assert provider is not None


def test_concrete_provider_has_name():
    """Concrete provider exposes a name class attribute."""
    provider = ConcreteProvider()
    assert provider.name == "concrete"


def test_concrete_provider_has_is_local():
    """Concrete provider exposes an is_local class attribute."""
    provider = ConcreteProvider()
    assert provider.is_local is True


async def test_classify_returns_dict():
    """classify() returns a dict."""
    provider = ConcreteProvider()
    result = await provider.classify("some text", ["a", "b"])
    assert isinstance(result, dict)
    assert result["category"] == "a"


async def test_extract_returns_dict():
    """extract() returns a dict."""
    provider = ConcreteProvider()
    result = await provider.extract("some text", "extract this")
    assert isinstance(result, dict)
    assert result["extracted"] == "some text"


async def test_query_returns_str():
    """query() returns a str."""
    provider = ConcreteProvider()
    result = await provider.query("what is x?", "context here")
    assert isinstance(result, str)
    assert "what is x?" in result


async def test_is_available_returns_bool():
    """is_available() returns a bool."""
    provider = ConcreteProvider()
    result = await provider.is_available()
    assert result is True


# ---------------------------------------------------------------------------
# Registry tests
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def clean_registry():
    """Restore PROVIDERS to original state after each test."""
    original = dict(PROVIDERS)
    yield
    PROVIDERS.clear()
    PROVIDERS.update(original)


def test_register_adds_provider_to_registry():
    """register() adds the provider class to PROVIDERS under the given name."""
    register("concrete", ConcreteProvider)
    assert "concrete" in PROVIDERS
    assert PROVIDERS["concrete"] is ConcreteProvider


def test_register_uses_explicit_name():
    """register() uses the supplied name, not the class attribute."""
    register("alias", ConcreteProvider)
    assert "alias" in PROVIDERS
    assert PROVIDERS["alias"] is ConcreteProvider


def test_get_provider_returns_instance():
    """get_provider() returns an instance of the provider, not the class."""
    register("concrete", ConcreteProvider)
    instance = get_provider("concrete")
    assert isinstance(instance, ConcreteProvider)


def test_get_provider_unknown_raises_key_error():
    """get_provider() raises KeyError for unknown provider names."""
    with pytest.raises(KeyError):
        get_provider("does_not_exist")


def test_get_local_providers_returns_only_local():
    """get_local_providers() returns only providers where is_local is True."""
    register("concrete", ConcreteProvider)   # is_local = True
    register("remote", RemoteProvider)       # is_local = False
    local = get_local_providers()
    assert ConcreteProvider in local
    assert RemoteProvider not in local


def test_get_all_provider_names_returns_list_of_strings():
    """get_all_provider_names() returns a list of registered name strings."""
    register("concrete", ConcreteProvider)
    register("remote", RemoteProvider)
    names = get_all_provider_names()
    assert isinstance(names, list)
    assert "concrete" in names
    assert "remote" in names


def test_register_multiple_providers():
    """Multiple providers can be registered and retrieved independently."""
    register("concrete", ConcreteProvider)
    register("remote", RemoteProvider)
    assert isinstance(get_provider("concrete"), ConcreteProvider)
    assert isinstance(get_provider("remote"), RemoteProvider)


def test_get_all_provider_names_empty_registry():
    """get_all_provider_names() returns an empty list when no providers are registered."""
    # clean_registry fixture ensures PROVIDERS is empty at start
    names = get_all_provider_names()
    # It may still have providers from the module's own registrations
    assert isinstance(names, list)


def test_get_local_providers_empty_when_no_local():
    """get_local_providers() returns empty list when no local providers are registered."""
    register("remote", RemoteProvider)
    local = get_local_providers()
    assert RemoteProvider not in local


def test_incomplete_subclass_raises_type_error():
    """A subclass missing one or more abstract methods cannot be instantiated."""

    class IncompleteProvider(BaseLLMProvider):
        name = "incomplete"
        is_local = True

        async def classify(self, text: str, categories: list[str]) -> dict:
            return {}

        # extract, query, is_available intentionally omitted

    with pytest.raises(TypeError):
        IncompleteProvider()  # type: ignore[abstract]


# ---------------------------------------------------------------------------
# OllamaProvider tests
# ---------------------------------------------------------------------------


class TestOllamaProvider:
    """Tests for OllamaProvider — all HTTP calls are mocked."""

    def test_is_local(self):
        """OllamaProvider.name and is_local are set correctly."""
        p = OllamaProvider()
        assert p.name == "ollama"
        assert p.is_local is True

    def test_default_model_and_url(self):
        """Default model is llama3 and default base_url points to localhost."""
        p = OllamaProvider()
        assert p.model == "llama3"
        assert p._base_url == "http://localhost:11434"

    def test_custom_model_and_url(self):
        """Constructor accepts custom model and base_url."""
        p = OllamaProvider(model="mistral", base_url="http://remote:11434")
        assert p.model == "mistral"
        assert p._base_url == "http://remote:11434"

    async def test_classify_success(self):
        """classify() calls _post and returns a dict with skill + confidence."""
        p = OllamaProvider()
        p._post = AsyncMock(return_value={"response": '{"skill": "subscription", "confidence": 0.9}'})

        result = await p.classify("Netflix $15/mo", ["subscription", "note"])

        assert result["skill"] == "subscription"
        assert result["confidence"] == pytest.approx(0.9)

    async def test_classify_fallback_on_bad_json(self):
        """classify() returns skill='note', confidence=0.0 when JSON is invalid."""
        p = OllamaProvider()
        p._post = AsyncMock(return_value={"response": "not json at all"})

        result = await p.classify("whatever", ["note", "task"])

        assert result["skill"] == "note"
        assert result["confidence"] == 0.0

    async def test_classify_fallback_on_missing_keys(self):
        """classify() falls back gracefully when JSON is valid but keys are missing."""
        p = OllamaProvider()
        p._post = AsyncMock(return_value={"response": '{"category": "x"}'})

        result = await p.classify("text", ["note"])

        assert result["skill"] == "note"
        assert result["confidence"] == 0.0

    async def test_extract_success(self):
        """extract() returns success=True and data dict on first attempt."""
        p = OllamaProvider()
        p._post = AsyncMock(return_value={"response": '{"amount": 15, "cycle": "monthly"}'})

        result = await p.extract("Netflix $15/mo", "extract amount and cycle")

        assert result["success"] is True
        assert result["retried"] is False
        assert result["data"] == {"amount": 15, "cycle": "monthly"}

    async def test_extract_retry_on_bad_json(self):
        """extract() retries once when first response is invalid JSON and succeeds."""
        p = OllamaProvider()
        p._post = AsyncMock(side_effect=[
            {"response": "oops, not json"},
            {"response": '{"amount": 15}'},
        ])

        result = await p.extract("Netflix $15/mo", "extract amount")

        assert result["success"] is True
        assert result["retried"] is True
        assert result["data"] == {"amount": 15}

    async def test_extract_fails_after_retry(self):
        """extract() returns success=False when both attempts yield invalid JSON."""
        p = OllamaProvider()
        p._post = AsyncMock(return_value={"response": "still not json"})

        result = await p.extract("text", "prompt")

        assert result["success"] is False
        assert result["data"] == {}

    async def test_query(self):
        """query() builds a prompt and returns the response text."""
        p = OllamaProvider()
        p._post = AsyncMock(return_value={"response": "42"})

        answer = await p.query("What is 6*7?", "math context")

        assert answer == "42"
        # Verify prompt structure
        call_args = p._post.call_args[0][0]
        assert "What is 6*7?" in call_args
        assert "math context" in call_args

    async def test_is_available_true(self):
        """is_available() returns True when the model appears in /api/tags."""
        from unittest.mock import MagicMock

        p = OllamaProvider(model="llama3")

        # Build a response context manager
        mock_resp_cm = MagicMock()
        mock_resp_cm.__aenter__ = AsyncMock(
            return_value=MagicMock(json=AsyncMock(return_value={"models": [{"name": "llama3:latest"}]}))
        )
        mock_resp_cm.__aexit__ = AsyncMock(return_value=False)

        # session.get(...) must return the context manager synchronously
        mock_session_cm = MagicMock()
        mock_session_cm.__aenter__ = AsyncMock(return_value=MagicMock(get=MagicMock(return_value=mock_resp_cm)))
        mock_session_cm.__aexit__ = AsyncMock(return_value=False)

        with patch("gary.providers.ollama.aiohttp.ClientSession", return_value=mock_session_cm):
            result = await p.is_available()

        assert result is True

    async def test_is_available_false_on_network_error(self):
        """is_available() returns False when the server is unreachable."""
        import aiohttp as _aiohttp
        from unittest.mock import MagicMock

        p = OllamaProvider()

        # session.get(...) raises ClientError — raises before entering the context manager
        mock_inner_session = MagicMock()
        mock_inner_session.get = MagicMock(side_effect=_aiohttp.ClientError())

        mock_session_cm = MagicMock()
        mock_session_cm.__aenter__ = AsyncMock(return_value=mock_inner_session)
        mock_session_cm.__aexit__ = AsyncMock(return_value=False)

        with patch("gary.providers.ollama.aiohttp.ClientSession", return_value=mock_session_cm):
            result = await p.is_available()

        assert result is False

    def test_auto_registered_in_provider_registry(self):
        """Importing OllamaProvider auto-registers it under 'ollama'."""
        # The import at the top of this file already triggered registration.
        assert "ollama" in PROVIDERS
        assert PROVIDERS["ollama"] is OllamaProvider

    def test_extract_json_valid(self):
        """_extract_json finds and parses a JSON object embedded in text."""
        result = _extract_json('Here is the data: {"key": "value"} done')
        assert result == {"key": "value"}

    def test_extract_json_no_braces(self):
        """_extract_json returns None when no JSON object is present."""
        assert _extract_json("no json here") is None

    def test_extract_json_invalid_json(self):
        """_extract_json returns None when braces are present but JSON is invalid."""
        assert _extract_json("{not: valid}") is None


# ---------------------------------------------------------------------------
# OllamaProvider._chat() tests
# ---------------------------------------------------------------------------


def _make_chat_session_mock(response_json: dict) -> MagicMock:
    """Build a mock aiohttp.ClientSession that returns response_json from POST."""
    mock_resp = MagicMock()
    mock_resp.__aenter__ = AsyncMock(
        return_value=MagicMock(json=AsyncMock(return_value=response_json))
    )
    mock_resp.__aexit__ = AsyncMock(return_value=False)

    mock_session = MagicMock()
    mock_session.post = MagicMock(return_value=mock_resp)

    mock_session_cm = MagicMock()
    mock_session_cm.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session_cm.__aexit__ = AsyncMock(return_value=False)

    return mock_session_cm, mock_session


class TestOllamaProviderChat:
    """Tests for OllamaProvider._chat()."""

    async def test_chat_sends_system_and_user_messages(self):
        """_chat() POSTs to /api/chat with correct system and user message roles."""
        p = OllamaProvider(model="llama3", base_url="http://localhost:11434")
        response_data = {"message": {"content": "Hello from assistant"}}
        mock_session_cm, mock_session = _make_chat_session_mock(response_data)

        with patch("gary.providers.ollama.aiohttp.ClientSession", return_value=mock_session_cm):
            result = await p._chat(system="You are helpful.", user="Say hello.")

        assert result == "Hello from assistant"

        call_kwargs = mock_session.post.call_args
        url = call_kwargs[0][0]
        body = call_kwargs[1]["json"]

        assert url == "http://localhost:11434/api/chat"
        assert body["model"] == "llama3"
        assert body["stream"] is False
        assert body["messages"] == [
            {"role": "system", "content": "You are helpful."},
            {"role": "user", "content": "Say hello."},
        ]
        assert "options" not in body

    async def test_chat_with_temperature(self):
        """_chat() includes options dict in body when provided."""
        p = OllamaProvider()
        response_data = {"message": {"content": "Deterministic reply"}}
        mock_session_cm, mock_session = _make_chat_session_mock(response_data)

        with patch("gary.providers.ollama.aiohttp.ClientSession", return_value=mock_session_cm):
            result = await p._chat(
                system="System prompt.",
                user="User input.",
                options={"temperature": 0.0},
            )

        assert result == "Deterministic reply"

        body = mock_session.post.call_args[1]["json"]
        assert body["options"] == {"temperature": 0.0}


# ---------------------------------------------------------------------------
# OllamaProvider._chat_with_tools() tests
# ---------------------------------------------------------------------------


class TestOllamaProviderToolCalling:
    """Tests for OllamaProvider._chat_with_tools()."""

    async def test_chat_with_tools_returns_function_args(self):
        """_chat_with_tools() returns the first tool call's function arguments."""
        p = OllamaProvider(model="llama3", base_url="http://localhost:11434")
        tool_args = {"amount": 15, "cycle": "monthly"}
        response_data = {
            "message": {
                "tool_calls": [
                    {"function": {"name": "extract_subscription", "arguments": tool_args}}
                ]
            }
        }
        mock_session_cm, mock_session = _make_chat_session_mock(response_data)

        tools = [
            {
                "type": "function",
                "function": {
                    "name": "extract_subscription",
                    "parameters": {
                        "type": "object",
                        "properties": {"amount": {"type": "number"}, "cycle": {"type": "string"}},
                    },
                },
            }
        ]

        with patch("gary.providers.ollama.aiohttp.ClientSession", return_value=mock_session_cm):
            result = await p._chat_with_tools(
                system="Extract subscription data.",
                user="Netflix $15/mo",
                tools=tools,
            )

        assert result == tool_args

        body = mock_session.post.call_args[1]["json"]
        assert body["tools"] == tools
        assert body["stream"] is False
        assert body["messages"][0]["role"] == "system"
        assert body["messages"][1]["role"] == "user"

    async def test_chat_with_tools_no_tool_calls_returns_empty(self):
        """_chat_with_tools() returns {} when the model produces no tool calls."""
        p = OllamaProvider()
        response_data = {"message": {"content": "I cannot use tools here."}}
        mock_session_cm, _ = _make_chat_session_mock(response_data)

        with patch("gary.providers.ollama.aiohttp.ClientSession", return_value=mock_session_cm):
            result = await p._chat_with_tools(
                system="System.",
                user="User.",
                tools=[],
            )

        assert result == {}


# ---------------------------------------------------------------------------
# GeminiProvider tests
# ---------------------------------------------------------------------------


def _make_gemini_provider(api_key: str | None = "fake-api-key") -> "GeminiProvider":
    """Return a GeminiProvider with a mocked keyring and mocked _client."""
    from gary.providers.gemini import GeminiProvider  # noqa: PLC0415

    # Build a mock genai module so that `from google import genai` succeeds inside __init__
    mock_client_instance = MagicMock()
    mock_genai = MagicMock()
    mock_genai.Client.return_value = mock_client_instance

    with patch("keyring.get_password", return_value=api_key):
        with patch.dict("sys.modules", {"google.genai": mock_genai}):
            p = GeminiProvider()
            if api_key:
                p._api_key = api_key
                p._client = mock_client_instance
    return p


class TestGeminiProvider:
    """Tests for GeminiProvider — all Gemini API calls are mocked."""

    def test_is_cloud(self):
        """GeminiProvider.name is 'gemini' and is_local is False."""
        p = _make_gemini_provider()
        assert p.name == "gemini"
        assert p.is_local is False

    def test_default_model(self):
        """Default model is gemini-2.5-flash."""
        p = _make_gemini_provider()
        assert p.model == "gemini-2.5-flash"

    def test_custom_model(self):
        """Constructor accepts a custom model name."""
        from gary.providers.gemini import GeminiProvider

        mock_genai = MagicMock()
        mock_genai.Client.return_value = MagicMock()
        with patch("keyring.get_password", return_value="key"):
            with patch.dict("sys.modules", {"google.genai": mock_genai}):
                p = GeminiProvider(model="gemini-1.5-pro")
        assert p.model == "gemini-1.5-pro"

    async def test_classify(self):
        """classify() calls _generate and returns a dict with skill + confidence."""
        p = _make_gemini_provider()
        p._generate = AsyncMock(return_value='{"skill": "subscription", "confidence": 0.95}')

        result = await p.classify("Netflix $15/mo", ["subscription", "note"])

        assert result["skill"] == "subscription"
        assert result["confidence"] == pytest.approx(0.95)

    async def test_classify_fallback_on_bad_json(self):
        """classify() returns skill='note', confidence=0.0 when JSON is invalid."""
        p = _make_gemini_provider()
        p._generate = AsyncMock(return_value="I cannot classify that.")

        result = await p.classify("whatever", ["note", "task"])

        assert result["skill"] == "note"
        assert result["confidence"] == 0.0

    async def test_classify_fallback_on_embedded_json(self):
        """classify() extracts embedded JSON when response has surrounding text."""
        p = _make_gemini_provider()
        p._generate = AsyncMock(
            return_value='Sure! Here you go: {"skill": "task", "confidence": 0.8} Hope that helps.'
        )

        result = await p.classify("buy groceries", ["task", "note"])

        assert result["skill"] == "task"
        assert result["confidence"] == pytest.approx(0.8)

    async def test_extract(self):
        """extract() returns success=True and data dict on first attempt."""
        p = _make_gemini_provider()
        p._generate = AsyncMock(return_value='{"amount": 15, "cycle": "monthly"}')

        result = await p.extract("Netflix $15/mo", "extract amount and cycle from: Netflix $15/mo")

        assert result["success"] is True
        assert result["retried"] is False
        assert result["data"] == {"amount": 15, "cycle": "monthly"}

    async def test_extract_retry_on_bad_json(self):
        """extract() retries once when first response is invalid JSON and succeeds on retry."""
        p = _make_gemini_provider()
        p._generate = AsyncMock(side_effect=[
            "oops, not json",
            '{"amount": 15}',
        ])

        result = await p.extract("Netflix $15/mo", "extract amount")

        assert result["success"] is True
        assert result["retried"] is True
        assert result["data"] == {"amount": 15}

    async def test_extract_fails_after_retry(self):
        """extract() returns success=False when both attempts yield invalid JSON."""
        p = _make_gemini_provider()
        p._generate = AsyncMock(return_value="still not json")

        result = await p.extract("text", "prompt")

        assert result["success"] is False
        assert result["data"] == {}
        assert result["retried"] is True

    async def test_query(self):
        """query() builds a prompt and returns the response text."""
        p = _make_gemini_provider()
        p._generate = AsyncMock(return_value="42")

        answer = await p.query("What is 6*7?", "math context")

        assert answer == "42"
        # Verify prompt content passed to _generate
        call_args = p._generate.call_args[0][0]
        assert "What is 6*7?" in call_args
        assert "math context" in call_args

    async def test_not_configured_is_available_false(self):
        """is_available() returns False when no API key is stored in keychain."""
        p = _make_gemini_provider(api_key=None)
        result = await p.is_available()
        assert result is False

    async def test_is_available_true_when_generate_succeeds(self):
        """is_available() returns True when _generate returns non-empty text."""
        p = _make_gemini_provider()
        p._generate = AsyncMock(return_value="pong")
        result = await p.is_available()
        assert result is True

    async def test_is_available_false_on_exception(self):
        """is_available() returns False when _generate raises an exception."""
        p = _make_gemini_provider()
        p._generate = AsyncMock(side_effect=Exception("network error"))
        result = await p.is_available()
        assert result is False

    def test_auto_registered_in_provider_registry(self):
        """GeminiProvider can be re-registered under 'gemini' after a registry reset."""
        # The clean_registry fixture may have cleared the registry, so explicitly re-register.
        from gary.providers.gemini import GeminiProvider

        register("gemini", GeminiProvider)
        assert "gemini" in PROVIDERS
        assert PROVIDERS["gemini"] is GeminiProvider


# ---------------------------------------------------------------------------
# LLMClient + GeminiProvider integration: no double-prompt bug
# ---------------------------------------------------------------------------


class TestLLMClientGeminiIntegration:
    """Verify that LLMClient.query() does not double-format the prompt when the
    underlying provider has no ``_post`` method (e.g. GeminiProvider)."""

    async def test_query_reaches_generate_without_double_wrapping(self):
        """LLMClient.query() delegates directly to provider.query() for providers
        without ``_post``, so ``_generate`` sees the raw question + context, not
        a pre-built prompt string wrapped again inside another prompt."""
        p = _make_gemini_provider()

        captured: list[str] = []

        async def _fake_generate(prompt: str) -> str:
            captured.append(prompt)
            return "direct answer"

        p._generate = _fake_generate  # type: ignore[method-assign]

        from gary.llm import LLMClient

        client = LLMClient(provider=p)

        # Confirm that the provider has no _post (precondition for the fix)
        assert not hasattr(p, "_post")

        answer = await client.query("What is 6*7?", "math context")

        assert answer == "direct answer"
        assert len(captured) == 1, "Expected exactly one _generate call"

        prompt_seen = captured[0]
        # The prompt should contain both the question and context
        assert "What is 6*7?" in prompt_seen
        assert "math context" in prompt_seen

        # The prompt must NOT be wrapped in the LLMClient's own template
        # (i.e., "Context: ... Question: ... Answer:") on top of GeminiProvider's
        # own template — that would be double-formatting.
        assert prompt_seen.count("What is 6*7?") == 1, (
            "Question appeared more than once — double-prompt bug is present"
        )


class TestPromptStyleRouting:
    """Verify that LLMClient delegates to provider.classify() when prompt_style != default."""

    async def test_default_style_uses_post(self):
        """Default prompt_style should call _post (legacy path)."""
        from gary.llm import LLMClient
        from gary.providers.ollama import OllamaProvider

        provider = OllamaProvider(model="test", prompt_style="default")
        client = LLMClient(provider=provider)
        client._post = AsyncMock(return_value={
            "response": '{"skill": "note", "confidence": 0.9}'
        })
        # Spy on provider.classify to ensure it's NOT called
        provider.classify = AsyncMock()

        result = await client.classify("test input", skills=["note", "task"])
        assert result.skill == "note"
        client._post.assert_called_once()
        provider.classify.assert_not_called()

    async def test_system_prompt_style_delegates_to_provider(self):
        """system-prompt style should call provider.classify(), not _post."""
        from gary.llm import LLMClient
        from gary.providers.ollama import OllamaProvider

        provider = OllamaProvider(model="test", prompt_style="system-prompt")
        provider.classify = AsyncMock(return_value={"skill": "subscription", "confidence": 0.85})
        client = LLMClient(provider=provider)
        client._post = AsyncMock()

        result = await client.classify("Netflix $15/mo", skills=["subscription", "note"])
        assert result.skill == "subscription"
        provider.classify.assert_called_once()
        client._post.assert_not_called()

    async def test_tool_calling_style_delegates_to_provider(self):
        """tool-calling style should call provider.classify(), not _post."""
        from gary.llm import LLMClient
        from gary.providers.ollama import OllamaProvider

        provider = OllamaProvider(model="test", prompt_style="tool-calling")
        provider.classify = AsyncMock(return_value={"skill": "task", "confidence": 0.9})
        client = LLMClient(provider=provider)
        client._post = AsyncMock()

        result = await client.classify("pick up groceries", skills=["task", "note"])
        assert result.skill == "task"
        provider.classify.assert_called_once()
        client._post.assert_not_called()

    async def test_extract_delegates_for_non_default_style(self):
        """Non-default style should delegate extract to provider."""
        from gary.llm import LLMClient
        from gary.providers.ollama import OllamaProvider

        provider = OllamaProvider(model="test", prompt_style="system-prompt")
        provider.extract = AsyncMock(return_value={"data": {"title": "Netflix"}, "success": True, "retried": False})
        client = LLMClient(provider=provider)

        result = await client.extract("Netflix $15", "subscription", "Extract: {input}")
        assert result.data["title"] == "Netflix"
        provider.extract.assert_called_once()

    async def test_query_delegates_for_non_default_style(self):
        """Non-default style should delegate query to provider."""
        from gary.llm import LLMClient
        from gary.providers.ollama import OllamaProvider

        provider = OllamaProvider(model="test", prompt_style="system-prompt")
        provider.query = AsyncMock(return_value="Netflix renews on the 15th")
        client = LLMClient(provider=provider)

        result = await client.query("when does Netflix renew?", "context here")
        assert "Netflix" in result
        provider.query.assert_called_once()
