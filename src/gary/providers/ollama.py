"""Ollama LLM provider — wraps the local Ollama HTTP API."""

from __future__ import annotations

import json

import aiohttp

from gary.providers import register
from gary.providers.base import BaseLLMProvider


def _extract_json(text: str) -> dict | None:
    """Try to extract a JSON object from text by finding first { to last }.

    Args:
        text: Raw text that may contain JSON.

    Returns:
        Parsed dict if valid JSON found, else None.
    """
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None


class OllamaProvider(BaseLLMProvider):
    """LLM provider backed by a locally-running Ollama server."""

    name = "ollama"
    is_local = True

    def __init__(
        self,
        model: str = "llama3",
        base_url: str = "http://localhost:11434",
        prompt_style: str = "default",
        temperature: float | None = None,
    ) -> None:
        self.model = model
        self._base_url = base_url
        self.prompt_style = prompt_style
        self._default_options: dict | None = (
            {"temperature": temperature} if temperature is not None else None
        )

    async def _post(self, prompt: str, options: dict | None = None) -> dict:
        """Send a prompt to Ollama and return the raw response JSON.

        Args:
            prompt: The prompt string to send.
            options: Optional model parameters (e.g. temperature) to include.

        Returns:
            The full JSON response from Ollama.
        """
        body: dict = {"model": self.model, "prompt": prompt, "stream": False}
        effective_options = options or self._default_options
        if effective_options:
            body["options"] = effective_options
        timeout = aiohttp.ClientTimeout(total=120)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                f"{self._base_url}/api/generate",
                json=body,
            ) as resp:
                return await resp.json()

    async def _chat(
        self,
        system: str,
        user: str,
        options: dict | None = None,
    ) -> str:
        """Send a chat request to Ollama using the /api/chat endpoint.

        Args:
            system: The system message content.
            user: The user message content.
            options: Optional model parameters (e.g. temperature) to include.

        Returns:
            The assistant's reply as a plain string.
        """
        body: dict = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
        }
        effective_options = options or self._default_options
        if effective_options:
            body["options"] = effective_options
        timeout = aiohttp.ClientTimeout(total=120)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                f"{self._base_url}/api/chat",
                json=body,
            ) as resp:
                data = await resp.json()
                return data["message"]["content"]

    async def _chat_with_tools(
        self,
        system: str,
        user: str,
        tools: list,
        options: dict | None = None,
    ) -> dict:
        """Send a chat request with tool definitions and return the first tool call args.

        Args:
            system: The system message content.
            user: The user message content.
            tools: List of tool definition dicts (OpenAI-compatible format).
            options: Optional model parameters (e.g. temperature) to include.

        Returns:
            The first tool call's function arguments dict, or empty dict if none.
        """
        body: dict = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "tools": tools,
            "stream": False,
        }
        effective_options = options or self._default_options
        if effective_options:
            body["options"] = effective_options
        timeout = aiohttp.ClientTimeout(total=120)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                f"{self._base_url}/api/chat",
                json=body,
            ) as resp:
                data = await resp.json()
                try:
                    return data["message"]["tool_calls"][0]["function"]["arguments"]
                except (KeyError, IndexError, TypeError):
                    return {}

    async def classify(self, text: str, categories: list[str]) -> dict:
        """Classify text into one of the given categories.

        Args:
            text: The input text to classify.
            categories: List of category names to choose from.

        Returns:
            A dict with "skill" and "confidence" keys.
        """
        skill_list = ", ".join(categories) if categories else "note, reminder, subscription, todo"
        skills = categories if categories else ["note", "reminder", "subscription", "todo"]

        if self.prompt_style == "tool-calling":
            tool = {
                "type": "function",
                "function": {
                    "name": "classify_input",
                    "description": "Classify user input into exactly one skill category",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "skill": {
                                "type": "string",
                                "enum": skills,
                                "description": "The skill category that best matches the input",
                            },
                            "confidence": {
                                "type": "number",
                                "minimum": 0,
                                "maximum": 1,
                                "description": "Confidence score between 0 and 1",
                            },
                        },
                        "required": ["skill", "confidence"],
                    },
                },
            }
            system = "You are a classification assistant. Classify the user's input by calling the classify_input function."
            result = await self._chat_with_tools(system, text, tools=[tool])
            if result and "skill" in result:
                return {"skill": result["skill"], "confidence": float(result.get("confidence", 0.9))}
            return {"skill": "note", "confidence": 0.0}

        elif self.prompt_style == "system-prompt":
            system = (
                "You are a classification assistant. Classify user input into exactly one skill.\n"
                f"Available skills: {skill_list}\n"
                'Respond with ONLY valid JSON: {"skill": "<name>", "confidence": <0-1>}\n'
                "Do not include any other text, markdown, or explanation."
            )
            raw = await self._chat(system, text)

        else:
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
            return {"skill": data["skill"], "confidence": float(data["confidence"])}
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            return {"skill": "note", "confidence": 0.0}

    async def extract(self, text: str, prompt: str) -> dict:
        """Extract structured data using a prompt template.

        The prompt may contain ``{input}`` and ``{context}`` placeholders but
        for provider-level extraction only ``{input}`` substitution is applied
        (the skill layer handles ``{context}`` before calling here).

        Args:
            text: The user input text.
            prompt: A prompt string (placeholders already filled by the caller).

        Returns:
            A dict with "data", "success", and "retried" keys.
        """
        if self.prompt_style == "system-prompt":
            system = (
                "You are a data extraction assistant. Extract structured data from the user's input.\n"
                "Respond with ONLY valid JSON, no other text."
            )
            raw = await self._chat(system, prompt)
        else:
            resp = await self._post(prompt)
            raw = resp.get("response", "")

        data = _extract_json(raw)
        if data is not None:
            return {"data": data, "success": True, "retried": False}

        # Retry once with correction prompt
        correction = (
            f"Your previous response was not valid JSON. "
            f"Please respond with ONLY valid JSON.\n"
            f"Original request: {prompt}\n"
            f"Your invalid response: {raw}\n"
            f"Respond with ONLY valid JSON:"
        )
        if self.prompt_style == "system-prompt":
            raw = await self._chat("Respond with ONLY valid JSON.", correction)
        else:
            resp = await self._post(correction)
            raw = resp.get("response", "")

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
        if self.prompt_style == "system-prompt":
            system = (
                "You are a helpful personal assistant. Answer questions based on the provided context.\n"
                f"Context:\n{context}"
            )
            return await self._chat(system, text)
        else:
            prompt = f"Context: {context}\n\nQuestion: {text}\n\nAnswer:"
            resp = await self._post(prompt)
            return resp.get("response", "")

    async def is_available(self) -> bool:
        """Check if the Ollama server is running and the model is available.

        Returns:
            True if the server is reachable and the configured model is listed.
        """
        try:
            timeout = aiohttp.ClientTimeout(total=10)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(f"{self._base_url}/api/tags") as resp:
                    data = await resp.json()
                    models = data.get("models", [])
                    return any(self.model in m.get("name", "") for m in models)
        except (aiohttp.ClientError, TimeoutError):
            return False


# Auto-register when this module is imported
register("ollama", OllamaProvider)
