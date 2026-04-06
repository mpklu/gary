"""Abstract base class for LLM providers."""

from __future__ import annotations

from abc import ABC, abstractmethod


class BaseLLMProvider(ABC):
    """Abstract base class that all LLM providers must implement.

    Class attributes:
        name: Unique identifier string for this provider (e.g. "ollama", "gemini").
        is_local: True if this provider runs locally (no data leaves the machine).
    """

    name: str
    is_local: bool

    @abstractmethod
    async def classify(self, text: str, categories: list[str]) -> dict:
        """Classify text into one of the given categories.

        Args:
            text: The input text to classify.
            categories: List of category names to choose from.

        Returns:
            A dict containing at minimum "category" and "confidence" keys.
        """

    @abstractmethod
    async def extract(self, text: str, prompt: str) -> dict:
        """Extract structured data from text using the given prompt.

        Args:
            text: The input text to extract data from.
            prompt: Extraction prompt/instructions for the model.

        Returns:
            A dict of extracted key-value pairs.
        """

    @abstractmethod
    async def query(self, text: str, context: str) -> str:
        """Answer a freeform question given optional context.

        Args:
            text: The question or query string.
            context: Additional context to ground the answer.

        Returns:
            The model's answer as a plain string.
        """

    @abstractmethod
    async def is_available(self) -> bool:
        """Check whether this provider is reachable and ready to serve requests.

        Returns:
            True if the provider can be used right now.
        """
