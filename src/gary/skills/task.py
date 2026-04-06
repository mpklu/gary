"""Task skill — extracts task details via LLM."""

from __future__ import annotations

from gary.llm import LLMClient
from gary.skills.base import BaseSkill, SkillResult

EXTRACTION_PROMPT = (
    "You are a JSON extraction assistant. "
    "Extract ONLY the following fields. "
    "Return ONLY valid JSON, no other text. "
    "Fields: description, due_date, priority (high/medium/low). "
    "Omit fields not mentioned.\n\n"
    "User input: {input}"
)


class TaskSkill(BaseSkill):
    """Extracts task information using an LLM."""

    name = "task"
    sensitivity_default = 2

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    async def process(self, text: str) -> SkillResult | None:
        """Extract task fields from text via the LLM.

        Args:
            text: The raw user input.

        Returns:
            A SkillResult with entry_type 'task', or None on failure.
        """
        result = await self.llm.extract(
            text=text,
            skill="task",
            prompt=EXTRACTION_PROMPT,
        )

        if not result.success:
            return None

        data = result.data
        title = data.get("description", text[:80])[:80]

        schedules: list[dict] = []
        if data.get("due_date"):
            schedules.append({
                "type": "deadline",
                "date": data["due_date"],
                "remind_before": "3d",
            })

        return SkillResult(
            entry_type="task",
            title=title,
            body=text,
            structured=data,
            sensitivity=self.sensitivity_default,
            schedules=schedules,
        )
