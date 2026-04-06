"""Skill router — classifies input and dispatches to the matched skill."""

from __future__ import annotations

from gary.llm import LLMClient
from gary.skills.base import SkillResult
from gary.skills.info import InfoSkill
from gary.skills.note import NoteSkill
from gary.skills.prescription import PrescriptionSkill
from gary.skills.subscription import SubscriptionSkill
from gary.skills.task import TaskSkill


class SkillRouter:
    """Routes user input to the appropriate skill via LLM classification."""

    CONFIDENCE_THRESHOLD = 0.5

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm
        self.skills: dict[str, object] = {
            "subscription": SubscriptionSkill(llm),
            "prescription": PrescriptionSkill(llm),
            "task": TaskSkill(llm),
            "guide": InfoSkill(name="guide"),
            "howto": InfoSkill(name="howto"),
            "recipe": InfoSkill(name="recipe"),
            "order": InfoSkill(name="order", sensitivity=3),
            "note": NoteSkill(),
        }

    async def classify(self, text: str) -> str:
        """Classify text into a skill name, falling back to 'note'.

        Args:
            text: The user input to classify.

        Returns:
            The skill name string.
        """
        result = await self.llm.classify(text, skills=list(self.skills.keys()))

        if result.confidence < self.CONFIDENCE_THRESHOLD:
            return "note"
        if result.skill not in self.skills:
            return "note"

        return result.skill

    async def route(self, text: str) -> SkillResult:
        """Classify input and dispatch to the matched skill.

        Uses the same classification logic as classify() to avoid
        duplicating the LLM call.

        Args:
            text: The user input to route.

        Returns:
            A SkillResult from the matched (or fallback) skill.
        """
        # Single LLM call for classification
        classify_result = await self.llm.classify(
            text, skills=list(self.skills.keys())
        )

        if (
            classify_result.confidence < self.CONFIDENCE_THRESHOLD
            or classify_result.skill not in self.skills
        ):
            skill_name = "note"
        else:
            skill_name = classify_result.skill

        skill = self.skills[skill_name]
        result = await skill.process(text)

        # Fall back to note on extraction failure
        if result is None:
            result = await self.skills["note"].process(text)

        result.classification_confidence = classify_result.confidence
        return result
