"""Base skill definitions and result dataclass."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class SkillResult:
    """Structured result from a skill's processing."""

    entry_type: str
    title: str
    body: str
    structured: dict = field(default_factory=dict)
    sensitivity: int = 2
    schedules: list[dict] = field(default_factory=list)
    classification_confidence: float = 0.0


class BaseSkill(ABC):
    """Abstract base class for all skills."""

    name: str = ""
    sensitivity_default: int = 2

    @abstractmethod
    async def process(self, text: str) -> SkillResult | None:
        """Process user input and return a structured result.

        Args:
            text: The raw user input text.

        Returns:
            A SkillResult if processing succeeds, else None.
        """
