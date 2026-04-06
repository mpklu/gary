"""Tests for the task skill."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from gary.llm import OllamaClient, ParseResult
from gary.skills.task import TaskSkill


@pytest.fixture()
def mock_llm():
    """Create a mock OllamaClient."""
    return AsyncMock(spec=OllamaClient)


@pytest.fixture()
def skill(mock_llm):
    """Create a TaskSkill with a mock LLM."""
    return TaskSkill(mock_llm)


async def test_extract_task_fields(skill, mock_llm):
    """Task skill extracts description, due_date, and priority from LLM."""
    mock_llm.extract.return_value = ParseResult(
        data={
            "description": "Buy groceries",
            "due_date": "2026-04-05",
            "priority": "high",
        },
        success=True,
    )

    result = await skill.process("I need to buy groceries by Saturday, high priority")

    assert result is not None
    assert result.entry_type == "task"
    assert result.title == "Buy groceries"
    assert result.structured["description"] == "Buy groceries"
    assert result.structured["due_date"] == "2026-04-05"
    assert result.structured["priority"] == "high"
    assert result.entry_type == "task"


async def test_task_with_due_date_creates_schedule(skill, mock_llm):
    """Task skill creates a deadline schedule when due_date is present."""
    mock_llm.extract.return_value = ParseResult(
        data={
            "description": "Submit report",
            "due_date": "2026-04-10",
            "priority": "medium",
        },
        success=True,
    )

    result = await skill.process("I must submit the report by April 10th")

    assert result is not None
    assert len(result.schedules) == 1
    assert result.schedules[0]["type"] == "deadline"
    assert result.schedules[0]["date"] == "2026-04-10"
    assert result.schedules[0]["remind_before"] == "3d"


async def test_task_sensitivity_is_2(skill, mock_llm):
    """Task skill has sensitivity level 2 (personal)."""
    mock_llm.extract.return_value = ParseResult(
        data={"description": "Call dentist"},
        success=True,
    )

    result = await skill.process("I should call the dentist")

    assert result is not None
    assert result.sensitivity == 2


async def test_returns_none_on_failure(skill, mock_llm):
    """Task skill returns None when LLM extraction fails."""
    mock_llm.extract.return_value = ParseResult(
        data={}, success=False
    )

    result = await skill.process("garbled nonsense input")

    assert result is None
