"""Tests for the skill router."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from gary.llm import ClassifyResult, OllamaClient
from gary.skills.router import SkillRouter


@pytest.fixture()
def mock_llm():
    """Create a mock OllamaClient."""
    return AsyncMock(spec=OllamaClient)


@pytest.fixture()
def router(mock_llm):
    """Create a SkillRouter with a mock LLM."""
    return SkillRouter(mock_llm)


async def test_routes_subscription(router, mock_llm):
    """Router dispatches to subscription skill on high-confidence classify."""
    mock_llm.classify.return_value = ClassifyResult(
        skill="subscription", confidence=0.9
    )
    mock_llm.extract.return_value = AsyncMock(
        success=True,
        data={"title": "Netflix", "amount": "$15/mo", "cycle": "monthly"},
    )

    result = await router.route("My Netflix subscription is $15/mo")

    assert result.entry_type == "subscription"
    assert result.classification_confidence == 0.9


async def test_falls_back_on_low_confidence(router, mock_llm):
    """Router falls back to note skill when confidence is below threshold."""
    mock_llm.classify.return_value = ClassifyResult(
        skill="subscription", confidence=0.3
    )

    result = await router.route("something vague about maybe subscribing")

    assert result.entry_type == "note"
    assert result.classification_confidence == 0.3


async def test_falls_back_on_unknown_skill(router, mock_llm):
    """Router falls back to note when classify returns an unknown skill."""
    mock_llm.classify.return_value = ClassifyResult(
        skill="weather", confidence=0.95
    )

    result = await router.route("What is the weather like?")

    assert result.entry_type == "note"
    assert result.classification_confidence == 0.95
