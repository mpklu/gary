"""Prescription skill — extracts prescription/medication details via LLM."""

from __future__ import annotations

from gary.llm import LLMClient
from gary.skills.base import BaseSkill, SkillResult

EXTRACTION_PROMPT = (
    "You are a JSON extraction assistant. "
    "Extract ONLY the following fields. "
    "Return ONLY valid JSON, no other text. "
    "Fields: medication, dosage, doctor, pharmacy, refill_cycle, quantity, instructions. "
    "Omit fields not mentioned.\n\n"
    "User input: {input}"
)

_DISCLAIMER = (
    "This is an automated reminder, not medical advice. "
    "Always verify with your pharmacist or doctor."
)


class PrescriptionSkill(BaseSkill):
    """Extracts prescription information using an LLM."""

    name = "prescription"
    sensitivity_default = 4

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    async def process(self, text: str) -> SkillResult | None:
        """Extract prescription fields from text via the LLM.

        Args:
            text: The raw user input.

        Returns:
            A SkillResult with entry_type 'prescription', or None on failure.
        """
        result = await self.llm.extract(
            text=text,
            skill="prescription",
            prompt=EXTRACTION_PROMPT,
        )

        if not result.success:
            return None

        data = result.data
        title = data.get("medication", text[:80])

        schedules: list[dict] = []
        if data.get("refill_cycle"):
            schedules.append({
                "type": "recurring",
                "cycle": data["refill_cycle"],
                "remind_before": "3d",
            })

        structured = {**data, "_disclaimer": _DISCLAIMER}

        return SkillResult(
            entry_type="prescription",
            title=title,
            body=text,
            structured=structured,
            sensitivity=self.sensitivity_default,
            schedules=schedules,
        )
