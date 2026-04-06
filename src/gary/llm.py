"""LLM facade — thin wrapper over a BaseLLMProvider that preserves the original interface.

All existing callers (daemon.py, skills/*, tags.py) continue to work unchanged because
``LLMClient`` exposes exactly the same methods and attributes as the old ``OllamaClient``.
``OllamaClient`` is kept as a backward-compatible alias.

Design note on ``_post`` delegation
------------------------------------
Existing tests mock ``client._post`` directly to control LLM responses.  To honour that
pattern, ``LLMClient.classify``, ``extract``, and ``query`` all call ``self._post`` —
just like the original ``OllamaClient`` did.  ``self._post`` in turn delegates to the
underlying provider's ``_post`` when available, so swapping providers at runtime still
works.  Only ``_post`` itself touches the provider; the higher-level methods never call
the provider directly.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

# Import OllamaProvider (also auto-registers it in the provider registry)
from gary.providers.ollama import OllamaProvider, _extract_json

if TYPE_CHECKING:
    from gary.providers.base import BaseLLMProvider


@dataclass
class ClassifyResult:
    """Result of classifying user input into a skill."""

    skill: str
    confidence: float


@dataclass
class ParseResult:
    """Result of extracting structured data from text."""

    data: dict
    success: bool
    retried: bool = field(default=False)


class LLMClient:
    """Facade over a ``BaseLLMProvider`` that presents the original OllamaClient interface.

    All high-level methods (classify, extract, query) call ``self._post``, which is the
    same contract as the original OllamaClient.  Existing tests that patch ``client._post``
    continue to work unchanged.

    The underlying provider can be swapped at runtime via the ``provider`` property;
    only ``_post`` and ``is_available`` are delegated to it directly.
    """

    def __init__(self, provider: BaseLLMProvider | None = None) -> None:
        self._provider: BaseLLMProvider = provider if provider is not None else OllamaProvider()

    # ------------------------------------------------------------------
    # Provider access
    # ------------------------------------------------------------------

    @property
    def provider(self) -> BaseLLMProvider:
        """The underlying LLM provider."""
        return self._provider

    @provider.setter
    def provider(self, value: BaseLLMProvider) -> None:
        self._provider = value

    # ------------------------------------------------------------------
    # Compatibility shims for attributes accessed by existing code
    # ------------------------------------------------------------------

    @property
    def model(self) -> str:
        """Delegate model name to the underlying provider (if it has one)."""
        return getattr(self._provider, "model", "")

    @property
    def _base_url(self) -> str:
        """Delegate base URL to the underlying provider (if it has one)."""
        return getattr(self._provider, "_base_url", "")

    # ------------------------------------------------------------------
    # Core transport — all high-level methods funnel through here so that
    # mocking ``client._post`` in tests captures every LLM call.
    # ------------------------------------------------------------------

    async def _post(self, prompt: str) -> dict:
        """Raw HTTP call — delegates to the provider's ``_post`` if available.

        Falls back to wrapping ``provider.query`` for providers that don't
        expose ``_post``.

        Args:
            prompt: The prompt string.

        Returns:
            The full JSON response dict (or a synthesised one for providers
            that don't expose a raw HTTP endpoint).
        """
        if hasattr(self._provider, "_post"):
            return await self._provider._post(prompt)  # type: ignore[attr-defined]
        # Generic fallback: wrap query()
        answer = await self._provider.query(prompt, "")
        return {"response": answer}

    # ------------------------------------------------------------------
    # Public interface (mirrors old OllamaClient exactly)
    # ------------------------------------------------------------------

    async def classify(
        self, text: str, skills: list[str] | None = None
    ) -> ClassifyResult:
        """Classify user input into a skill.

        For providers that expose ``_post`` (e.g. OllamaProvider) the prompt
        is built here and sent via ``_post`` — matching the legacy behaviour and
        keeping existing test mocks intact.

        For providers without ``_post`` (e.g. GeminiProvider) we delegate
        directly to ``provider.classify()`` and wrap the result.

        Args:
            text: The user input text to classify.
            skills: Optional list of skill names to choose from.

        Returns:
            A ClassifyResult with the matched skill and confidence.
        """
        categories = skills or []

        # Delegate to provider.classify() when:
        # - provider has no _post (e.g. Gemini), OR
        # - provider has a non-default prompt_style (system-prompt, tool-calling)
        provider_style = getattr(self._provider, "prompt_style", "default")
        if not hasattr(self._provider, "_post") or provider_style != "default":
            result = await self._provider.classify(text, categories)
            return ClassifyResult(
                skill=result.get("skill", "note"),
                confidence=float(result.get("confidence", 0.0)),
            )

        # Legacy path: build prompt and use _post so tests can mock it
        skill_list = ", ".join(skills) if skills else "note, reminder, subscription, todo"
        prompt = (
            f"Classify the following user input into exactly one skill.\n"
            f"Available skills: {skill_list}\n"
            f"User input: {text}\n\n"
            f'Respond with ONLY valid JSON: {{"skill": "<name>", "confidence": <0-1>}}'
        )

        resp = await self._post(prompt)
        raw = resp.get("response", "")

        try:
            data = json.loads(raw)
            return ClassifyResult(
                skill=data["skill"],
                confidence=float(data["confidence"]),
            )
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            return ClassifyResult(skill="note", confidence=0.0)

    async def extract(self, text: str, skill: str, prompt: str) -> ParseResult:
        """Extract structured data using a skill-specific prompt.

        For providers that expose ``_post`` (e.g. OllamaProvider) the filled
        prompt is forwarded via ``_post``.

        For providers without ``_post`` (e.g. GeminiProvider) we delegate
        directly to ``provider.extract()`` and wrap the result.

        Args:
            text: The user input text.
            skill: The skill name (used to fill the ``{context}`` placeholder).
            prompt: A prompt template with ``{input}`` and ``{context}`` placeholders.

        Returns:
            A ParseResult with the extracted data.
        """
        filled_prompt = prompt.replace("{input}", text).replace("{context}", skill)

        provider_style = getattr(self._provider, "prompt_style", "default")
        if not hasattr(self._provider, "_post") or provider_style != "default":
            result = await self._provider.extract(text, filled_prompt)
            return ParseResult(
                data=result.get("data", {}),
                success=result.get("success", False),
                retried=result.get("retried", False),
            )

        # Legacy path: use _post so tests can mock it
        resp = await self._post(filled_prompt)
        raw = resp.get("response", "")

        data = _extract_json(raw)
        if data is not None:
            return ParseResult(data=data, success=True)

        # Retry once with correction prompt
        correction_prompt = (
            f"Your previous response was not valid JSON. "
            f"Please respond with ONLY valid JSON.\n"
            f"Original request: {filled_prompt}\n"
            f"Your invalid response: {raw}\n"
            f"Respond with ONLY valid JSON:"
        )
        resp = await self._post(correction_prompt)
        raw = resp.get("response", "")

        data = _extract_json(raw)
        if data is not None:
            return ParseResult(data=data, success=True, retried=True)

        return ParseResult(data={}, success=False)

    async def query(self, question: str, context: str) -> str:
        """Freeform Q&A query.

        For providers that expose ``_post`` (e.g. OllamaProvider) the prompt
        is built here and sent via ``_post`` — matching the legacy behaviour and
        keeping existing test mocks intact.

        For providers without ``_post`` (e.g. GeminiProvider) we delegate
        directly to ``provider.query()`` to avoid double-formatting the prompt.

        Args:
            question: The user's question.
            context: Additional context for the query.

        Returns:
            The response text from the LLM.
        """
        provider_style = getattr(self._provider, "prompt_style", "default")
        if not hasattr(self._provider, "_post") or provider_style != "default":
            return await self._provider.query(question, context)

        # Legacy path: build prompt and use _post so tests can mock it
        prompt = f"Context: {context}\n\nQuestion: {question}\n\nAnswer:"
        resp = await self._post(prompt)
        return resp.get("response", "")

    async def is_available(self) -> bool:
        """Check if the underlying provider is reachable and ready.

        Returns:
            True if the provider can be used right now.
        """
        return await self._provider.is_available()


# Backward-compatible alias — all existing imports of ``OllamaClient`` continue to work.
OllamaClient = LLMClient
