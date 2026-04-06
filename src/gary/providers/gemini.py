"""Gemini LLM provider — wraps the Google Generative AI (google-genai) SDK."""

from __future__ import annotations

import asyncio
import json

import keyring

from gary.providers import register
from gary.providers.base import BaseLLMProvider
from gary.providers.ollama import _extract_json


class GeminiProvider(BaseLLMProvider):
    """LLM provider backed by the Google Gemini API (cloud, not local)."""

    name = "gemini"
    is_local = False

    def __init__(self, model: str = "gemini-2.5-flash") -> None:
        self.model = model
        self._api_key: str | None = keyring.get_password("com.gary.assistant", "gemini_api_key")
        self._client = None
        if self._api_key:
            from google import genai  # type: ignore[import-untyped]

            self._client = genai.Client(api_key=self._api_key)

    # ------------------------------------------------------------------
    # Internal transport
    # ------------------------------------------------------------------

    async def _generate(self, prompt: str) -> str:
        """Send a prompt to Gemini and return the response text.

        ``generate_content`` is synchronous in the google-genai SDK, so we
        dispatch it to a thread pool to avoid blocking the event loop.

        Args:
            prompt: The prompt string to send.

        Returns:
            The text portion of the model's response.
        """
        if self._client is None:
            return ""

        def _sync_generate() -> str:
            response = self._client.models.generate_content(  # type: ignore[union-attr]
                model=self.model,
                contents=prompt,
            )
            return response.text

        return await asyncio.to_thread(_sync_generate)

    # ------------------------------------------------------------------
    # BaseLLMProvider interface
    # ------------------------------------------------------------------

    async def classify(self, text: str, categories: list[str]) -> dict:
        """Classify text into one of the given categories.

        Args:
            text: The input text to classify.
            categories: List of category names to choose from.

        Returns:
            A dict with "skill" and "confidence" keys.
        """
        skill_list = ", ".join(categories) if categories else "note, reminder, subscription, todo"
        prompt = (
            f"Classify the following user input into exactly one skill.\n"
            f"Available skills: {skill_list}\n"
            f"User input: {text}\n\n"
            f'Respond with ONLY valid JSON: {{"skill": "<name>", "confidence": <0-1>}}'
        )

        raw = await self._generate(prompt)

        try:
            data = json.loads(raw)
            return {"skill": data["skill"], "confidence": float(data["confidence"])}
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            # Try extracting embedded JSON before giving up
            extracted = _extract_json(raw)
            if extracted is not None:
                try:
                    return {
                        "skill": extracted["skill"],
                        "confidence": float(extracted["confidence"]),
                    }
                except (KeyError, TypeError, ValueError):
                    pass
            return {"skill": "note", "confidence": 0.0}

    async def extract(self, text: str, prompt: str) -> dict:
        """Extract structured data using a prompt template.

        Args:
            text: The user input text (unused directly — the caller fills
                  ``{input}`` placeholders before passing the prompt).
            prompt: A fully-filled prompt string for extraction.

        Returns:
            A dict with "data", "success", and "retried" keys.
        """
        raw = await self._generate(prompt)

        data = _extract_json(raw)
        if data is not None:
            return {"data": data, "success": True, "retried": False}

        # Retry once with a correction prompt
        correction_prompt = (
            f"Your previous response was not valid JSON. "
            f"Please respond with ONLY valid JSON.\n"
            f"Original request: {prompt}\n"
            f"Your invalid response: {raw}\n"
            f"Respond with ONLY valid JSON:"
        )
        raw = await self._generate(correction_prompt)

        data = _extract_json(raw)
        if data is not None:
            return {"data": data, "success": True, "retried": True}

        return {"data": {}, "success": False, "retried": True}

    async def query(self, text: str, context: str) -> str:
        """Answer a freeform question given optional context.

        Args:
            text: The question or query string.
            context: Additional context to ground the answer.

        Returns:
            The model's answer as a plain string.
        """
        prompt = f"Context: {context}\n\nQuestion: {text}\n\nAnswer:"
        return await self._generate(prompt)

    async def is_available(self) -> bool:
        """Check whether the Gemini provider is configured and reachable.

        Returns:
            False immediately if no API key is stored.  Otherwise attempts a
            minimal generation call and returns True on success.
        """
        if not self._api_key or self._client is None:
            return False
        try:
            result = await self._generate("ping")
            return bool(result)
        except Exception:
            return False


# Auto-register when this module is imported
register("gemini", GeminiProvider)
