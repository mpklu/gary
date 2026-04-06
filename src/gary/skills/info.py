"""Generic info skill — used for guide, how-to, recipe, order, and similar types.

These types don't need LLM extraction — just classification determines the type.
The body is stored as-is with a truncated title.
"""

from __future__ import annotations

from gary.skills.base import BaseSkill, SkillResult


class InfoSkill(BaseSkill):
    """Generic skill for informational entry types."""

    def __init__(
        self,
        name: str,
        sensitivity: int = 2,
    ) -> None:
        self.name = name
        self.sensitivity_default = sensitivity

    async def process(self, text: str) -> SkillResult | None:
        title = text[:80] + "..." if len(text) > 80 else text

        return SkillResult(
            entry_type=self.name,
            title=title,
            body=text,
            sensitivity=self.sensitivity_default,
        )
