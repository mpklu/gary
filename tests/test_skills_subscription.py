"""Tests for the subscription skill."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from gary.llm import OllamaClient, ParseResult
from gary.skills.subscription import SubscriptionSkill


@pytest.fixture()
def mock_llm():
    """Create a mock OllamaClient."""
    return AsyncMock(spec=OllamaClient)


@pytest.fixture()
def skill(mock_llm):
    """Create a SubscriptionSkill with a mock LLM."""
    return SubscriptionSkill(mock_llm)


async def test_extract_subscription_fields(skill, mock_llm):
    """Subscription skill extracts title, amount, and cycle from LLM."""
    mock_llm.extract.return_value = ParseResult(
        data={"title": "Spotify", "amount": "$9.99", "cycle": "monthly"},
        success=True,
    )

    result = await skill.process("Spotify subscription $9.99/month")

    assert result is not None
    assert result.entry_type == "subscription"
    assert result.structured["title"] == "Spotify"
    assert result.structured["amount"] == "$9.99"
    assert result.structured["cycle"] == "monthly"
    assert result.sensitivity == 3
    assert result.schedules == []


async def test_extract_with_renewal_date(skill, mock_llm):
    """Subscription skill creates a renewal schedule when date is present."""
    mock_llm.extract.return_value = ParseResult(
        data={
            "title": "Adobe CC",
            "amount": "$54.99",
            "cycle": "monthly",
            "renewal_date": "2026-05-01",
        },
        success=True,
    )

    result = await skill.process("Adobe CC renews May 1st for $54.99/mo")

    assert result is not None
    assert len(result.schedules) == 1
    assert result.schedules[0]["type"] == "renewal"
    assert result.schedules[0]["date"] == "2026-05-01"
    assert result.schedules[0]["remind_before"] == "3d"


async def test_returns_none_on_extraction_failure(skill, mock_llm):
    """Subscription skill returns None when LLM extraction fails."""
    mock_llm.extract.return_value = ParseResult(
        data={}, success=False
    )

    result = await skill.process("garbled nonsense input")

    assert result is None
