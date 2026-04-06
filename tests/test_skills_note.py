"""Tests for the note skill."""

from __future__ import annotations

import pytest

from gary.skills.note import NoteSkill


@pytest.fixture()
def skill():
    """Create a NoteSkill instance."""
    return NoteSkill()


async def test_captures_raw_input(skill):
    """Note skill captures full text as body and short text as title."""
    text = "Buy milk on the way home"
    result = await skill.process(text)

    assert result is not None
    assert result.entry_type == "note"
    assert result.title == text
    assert result.body == text
    assert result.sensitivity == 2


async def test_truncates_long_title(skill):
    """Note skill truncates title to 80 chars with ellipsis."""
    text = "A" * 120
    result = await skill.process(text)

    assert result is not None
    assert result.title == "A" * 80 + "..."
    assert result.body == text
    assert len(result.title) == 83
