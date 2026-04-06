"""Note skill — captures raw input as a plain note."""

from __future__ import annotations

from gary.skills.base import BaseSkill, SkillResult


class NoteSkill(BaseSkill):
    """Simple note-taking skill that requires no LLM."""

    name = "note"
    sensitivity_default = 2

    async def process(self, text: str) -> SkillResult | None:
        """Capture text as a note with a truncated title.

        Args:
            text: The raw user input.

        Returns:
            A SkillResult with entry_type 'note'.
        """
        title = text[:80] + "..." if len(text) > 80 else text

        return SkillResult(
            entry_type="note",
            title=title,
            body=text,
            sensitivity=self.sensitivity_default,
        )
