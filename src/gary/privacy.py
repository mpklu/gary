"""Privacy Guard — two-pass sensitivity check and cloud LLM audit logging.

Pass 1 (check_input): classifies user input text via a local LLM.
Pass 2 (check_entries): reads the sensitivity column of entries pulled into context.
Combined (check_and_gate): runs both passes and returns the higher-sensitivity result.
All cloud LLM interactions should be logged via log_audit().
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Callable

import aiosqlite

from gary.db import execute, execute_insert

logger = logging.getLogger(__name__)

_SENSITIVITY_PROMPT = """\
Classify whether this text contains sensitive personal information.
Sensitive = financial (account numbers, income, card details), health/medical,
passwords/credentials, legal, sexual, or private relationships.

Text: "{text}"

Respond with JSON: {"sensitive": true/false, "reason": "brief explanation", "level": 1-5}"""


@dataclass
class SensitivityResult:
    """Result of a sensitivity check."""

    is_sensitive: bool
    reason: str | None  # e.g. "contains financial info" or "retrieved entries contain health data (Level 4)"
    source: str  # "input_check" or "entry_check"
    max_level: int  # 0-5


class PrivacyGuard:
    """Two-pass privacy guard for protecting sensitive data from cloud LLM providers.

    Pass 1 (check_input): uses a local LLM to classify whether user input is sensitive.
    Pass 2 (check_entries): checks the max(sensitivity) of entries in the DB by ID.
    Combined (check_and_gate): runs both passes and returns the higher-sensitivity result.
    """

    SENSITIVITY_THRESHOLD = 3  # Level 3+ triggers warning

    def __init__(
        self,
        get_local_provider: Callable,
        conn: aiosqlite.Connection,
    ) -> None:
        """Initialise the PrivacyGuard.

        Args:
            get_local_provider: Callable that returns a local LLM provider instance,
                or None if no local provider is available.
            conn: An open aiosqlite database connection.
        """
        self._get_local_provider = get_local_provider
        self._conn = conn

    async def check_input(self, text: str) -> SensitivityResult:
        """Pass 1: classify input text sensitivity via a local LLM.

        Gets a local provider via the callback. If none is available, raises RuntimeError.
        Sends the sensitivity classification prompt via provider._post().
        Parses JSON response. On parse failure, assumes not sensitive (level 0).

        Args:
            text: The user input text to classify.

        Returns:
            A SensitivityResult with source="input_check".

        Raises:
            RuntimeError: If no local provider is available.
        """
        provider = self._get_local_provider()
        if provider is None:
            raise RuntimeError(
                "No local LLM provider available for privacy check. "
                "A local provider (e.g. ollama) is required to classify sensitive input."
            )

        prompt = _SENSITIVITY_PROMPT.replace("{text}", text)

        try:
            resp = await provider._post(prompt)
            raw = resp.get("response", "")
            data = json.loads(raw)
            sensitive = bool(data.get("sensitive", False))
            level = int(data.get("level", 0))
            reason = data.get("reason") or None
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            # On parse failure, assume not sensitive
            logger.debug("privacy.check_input: failed to parse LLM response, assuming not sensitive")
            sensitive = False
            level = 0
            reason = None

        return SensitivityResult(
            is_sensitive=sensitive and level >= self.SENSITIVITY_THRESHOLD,
            reason=reason,
            source="input_check",
            max_level=level,
        )

    async def check_entries(
        self,
        entry_ids: list[int],
        threshold: int | None = None,
    ) -> SensitivityResult:
        """Pass 2: check max(sensitivity) of entries by ID.

        Pure DB read — SELECT MAX(sensitivity) FROM entries WHERE id IN (...).
        If max >= threshold (default SENSITIVITY_THRESHOLD), is_sensitive=True.
        Empty entry_ids → not sensitive.

        Args:
            entry_ids: List of entry IDs whose sensitivity to check.
            threshold: Sensitivity level that triggers the warning. Defaults to
                SENSITIVITY_THRESHOLD (3).

        Returns:
            A SensitivityResult with source="entry_check".
        """
        if threshold is None:
            threshold = self.SENSITIVITY_THRESHOLD

        if not entry_ids:
            return SensitivityResult(
                is_sensitive=False,
                reason=None,
                source="entry_check",
                max_level=0,
            )

        placeholders = ",".join("?" for _ in entry_ids)
        rows = await execute(
            self._conn,
            f"SELECT MAX(sensitivity) AS max_sens FROM entries WHERE id IN ({placeholders})",
            tuple(entry_ids),
        )

        max_level: int = 0
        if rows and rows[0]["max_sens"] is not None:
            max_level = int(rows[0]["max_sens"])

        is_sensitive = max_level >= threshold
        reason = (
            f"retrieved entries contain sensitive data (Level {max_level})"
            if is_sensitive
            else None
        )

        return SensitivityResult(
            is_sensitive=is_sensitive,
            reason=reason,
            source="entry_check",
            max_level=max_level,
        )

    async def check_and_gate(
        self,
        text: str,
        entry_ids: list[int] | None = None,
    ) -> SensitivityResult:
        """Run both passes and return the higher-sensitivity result.

        Calls check_input first, then check_entries if entry_ids are provided.
        Returns whichever result has the higher max_level.

        Args:
            text: The user input text (for Pass 1).
            entry_ids: Optional list of entry IDs to check (for Pass 2).

        Returns:
            The SensitivityResult with the highest max_level.
        """
        input_result = await self.check_input(text)

        if not entry_ids:
            return input_result

        entry_result = await self.check_entries(entry_ids)

        if entry_result.max_level >= input_result.max_level:
            return entry_result
        return input_result

    async def log_audit(
        self,
        action: str,
        provider: str,
        sensitivity: SensitivityResult,
        user_decision: str,
    ) -> None:
        """INSERT a row into the privacy_audit table.

        Args:
            action: A short description of the action taken (e.g. "query", "extract").
            provider: The cloud provider name (e.g. "gemini").
            sensitivity: The SensitivityResult from a prior check.
            user_decision: The user's decision (e.g. "proceed", "cancelled").
        """
        await execute_insert(
            self._conn,
            "INSERT INTO privacy_audit (action, provider, sensitivity_level, reason, user_decision) "
            "VALUES (?, ?, ?, ?, ?)",
            (action, provider, sensitivity.max_level, sensitivity.reason, user_decision),
        )
