"""Tests for the Ollama LLM client."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from gary.llm import ClassifyResult, OllamaClient, ParseResult


@pytest.fixture()
def client():
    """Create an OllamaClient instance for testing."""
    return OllamaClient()


async def test_classify_returns_skill_name(client):
    """classify should return the skill name and confidence from valid JSON."""
    mock_response = {"response": json.dumps({"skill": "reminder", "confidence": 0.95})}

    with patch.object(client, "_post", new_callable=AsyncMock, return_value=mock_response):
        result = await client.classify("remind me to call mom tomorrow")

    assert isinstance(result, ClassifyResult)
    assert result.skill == "reminder"
    assert result.confidence == 0.95


async def test_classify_fallback_on_malformed_json(client):
    """classify should fall back to note with confidence 0.0 on malformed JSON."""
    mock_response = {"response": "not json at all"}

    with patch.object(client, "_post", new_callable=AsyncMock, return_value=mock_response):
        result = await client.classify("some random text")

    assert result.skill == "note"
    assert result.confidence == 0.0


async def test_extract_returns_structured_data(client):
    """extract should return structured data from valid JSON response."""
    subscription_data = {
        "name": "Netflix",
        "amount": 15.99,
        "frequency": "monthly",
    }
    mock_response = {"response": json.dumps(subscription_data)}

    with patch.object(client, "_post", new_callable=AsyncMock, return_value=mock_response):
        result = await client.extract(
            "Netflix costs $15.99 per month",
            "subscription",
            "Extract subscription details from: {input} (context: {context})",
        )

    assert isinstance(result, ParseResult)
    assert result.success is True
    assert result.retried is False
    assert result.data["name"] == "Netflix"
    assert result.data["amount"] == 15.99
    assert result.data["frequency"] == "monthly"


async def test_extract_retries_on_malformed_json(client):
    """extract should retry once on malformed JSON, and set retried=True on success."""
    subscription_data = {
        "name": "Spotify",
        "amount": 9.99,
        "frequency": "monthly",
    }
    broken_response = {"response": "Here is the data: {invalid json..."}
    valid_response = {"response": json.dumps(subscription_data)}

    mock_post = AsyncMock(side_effect=[broken_response, valid_response])

    with patch.object(client, "_post", mock_post):
        result = await client.extract(
            "Spotify is $9.99/month",
            "subscription",
            "Extract subscription details from: {input} (context: {context})",
        )

    assert result.success is True
    assert result.retried is True
    assert result.data["name"] == "Spotify"
    assert mock_post.call_count == 2


async def test_query_returns_text(client):
    """query should return the response text from the LLM."""
    mock_response = {"response": "Your next payment is due on April 15th."}

    with patch.object(client, "_post", new_callable=AsyncMock, return_value=mock_response):
        result = await client.query(
            "When is my next payment due?",
            "User has a Netflix subscription renewed on the 15th of each month.",
        )

    assert result == "Your next payment is due on April 15th."
