"""Tests for the prescription skill."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from gary.llm import OllamaClient, ParseResult
from gary.skills.prescription import PrescriptionSkill


@pytest.fixture()
def mock_llm():
    """Create a mock OllamaClient."""
    return AsyncMock(spec=OllamaClient)


@pytest.fixture()
def skill(mock_llm):
    """Create a PrescriptionSkill with a mock LLM."""
    return PrescriptionSkill(mock_llm)


async def test_extract_prescription_fields(skill, mock_llm):
    """Prescription skill extracts medication, dosage, and doctor from LLM."""
    mock_llm.extract.return_value = ParseResult(
        data={"medication": "Lisinopril", "dosage": "20mg", "doctor": "Dr. Smith"},
        success=True,
    )

    result = await skill.process("Lisinopril 20mg prescribed by Dr. Smith")

    assert result is not None
    assert result.entry_type == "prescription"
    assert result.structured["medication"] == "Lisinopril"
    assert result.structured["dosage"] == "20mg"
    assert result.structured["doctor"] == "Dr. Smith"
    assert result.entry_type == "prescription"


async def test_prescription_with_refill_creates_schedule(skill, mock_llm):
    """Prescription skill creates a recurring schedule when refill_cycle is present."""
    mock_llm.extract.return_value = ParseResult(
        data={
            "medication": "Metformin",
            "dosage": "500mg",
            "refill_cycle": "30 days",
        },
        success=True,
    )

    result = await skill.process("Metformin 500mg refill every 30 days")

    assert result is not None
    assert len(result.schedules) == 1
    assert result.schedules[0]["type"] == "recurring"
    assert result.schedules[0]["cycle"] == "30 days"
    assert result.schedules[0]["remind_before"] == "3d"


async def test_prescription_sensitivity_is_4(skill):
    """Prescription skill has sensitivity level 4 for health data."""
    assert skill.sensitivity_default == 4


async def test_prescription_includes_disclaimer(skill, mock_llm):
    """Prescription skill includes a medical disclaimer in structured data."""
    mock_llm.extract.return_value = ParseResult(
        data={"medication": "Aspirin", "dosage": "81mg"},
        success=True,
    )

    result = await skill.process("Aspirin 81mg daily")

    assert result is not None
    assert "_disclaimer" in result.structured
    assert "not medical advice" in result.structured["_disclaimer"]
    assert "pharmacist or doctor" in result.structured["_disclaimer"]


async def test_returns_none_on_failure(skill, mock_llm):
    """Prescription skill returns None when LLM extraction fails."""
    mock_llm.extract.return_value = ParseResult(
        data={}, success=False
    )

    result = await skill.process("garbled nonsense input")

    assert result is None
