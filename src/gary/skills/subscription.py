"""Subscription skill — extracts subscription details via LLM."""

from __future__ import annotations

from gary.llm import LLMClient
from gary.skills.base import BaseSkill, SkillResult

EXTRACTION_PROMPT = (
    "You are a JSON extraction assistant. "
    "Extract ONLY the following fields. "
    "Return ONLY valid JSON, no other text. "
    "Fields: title, amount, cycle, renewal_date, cancellation_terms. "
    "Omit fields not mentioned.\n\n"
    "User input: {input}"
)


class SubscriptionSkill(BaseSkill):
    """Extracts subscription information using an LLM."""

    name = "subscription"
    sensitivity_default = 3

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    async def process(self, text: str) -> SkillResult | None:
        """Extract subscription fields from text via the LLM.

        Args:
            text: The raw user input.

        Returns:
            A SkillResult with entry_type 'subscription', or None on failure.
        """
        result = await self.llm.extract(
            text=text,
            skill="subscription",
            prompt=EXTRACTION_PROMPT,
        )

        if not result.success:
            return None

        data = result.data
        title = data.get("title", text[:80])

        schedules: list[dict] = []
        if data.get("renewal_date"):
            schedules.append({
                "type": "renewal",
                "date": data["renewal_date"],
                "remind_before": "3d",
            })

        return SkillResult(
            entry_type="subscription",
            title=title,
            body=text,
            structured=data,
            sensitivity=self.sensitivity_default,
            schedules=schedules,
        )
