from dataclasses import dataclass, field


@dataclass
class MetricsTracker:
    """In-memory tracker for LLM quality metrics."""

    _classifications: list[dict] = field(default_factory=list)
    _extractions: list[dict] = field(default_factory=list)

    def record_classification(self, skill: str, confidence: float, fell_back: bool) -> None:
        """Record a classification event.

        Args:
            skill: The skill that was classified
            confidence: Confidence score (0.0-1.0)
            fell_back: Whether the classification fell back to a default
        """
        self._classifications.append({
            "skill": skill,
            "confidence": confidence,
            "fell_back": fell_back,
        })

    def record_extraction(self, success: bool, retried: bool) -> None:
        """Record an extraction event.

        Args:
            success: Whether extraction succeeded
            retried: Whether extraction required a retry
        """
        self._extractions.append({
            "success": success,
            "retried": retried,
        })

    def summary(self) -> dict:
        """Return a summary of metrics.

        Returns:
            dict with keys:
            - total_classifications: count of classifications
            - fallback_count: count of classifications that fell back
            - fallback_rate: fallback_count / total_classifications (0.0 if no classifications)
            - total_extractions: count of extractions
            - extraction_success_rate: successful / total_extractions (0.0 if no extractions)
            - extraction_retry_rate: retried / total_extractions (0.0 if no extractions)
        """
        total_classifications = len(self._classifications)
        fallback_count = sum(1 for c in self._classifications if c["fell_back"])
        fallback_rate = (
            fallback_count / total_classifications
            if total_classifications > 0
            else 0.0
        )

        total_extractions = len(self._extractions)
        successful_extractions = sum(1 for e in self._extractions if e["success"])
        extraction_success_rate = (
            successful_extractions / total_extractions
            if total_extractions > 0
            else 0.0
        )
        retried_extractions = sum(1 for e in self._extractions if e["retried"])
        extraction_retry_rate = (
            retried_extractions / total_extractions
            if total_extractions > 0
            else 0.0
        )

        return {
            "total_classifications": total_classifications,
            "fallback_count": fallback_count,
            "fallback_rate": fallback_rate,
            "total_extractions": total_extractions,
            "extraction_success_rate": extraction_success_rate,
            "extraction_retry_rate": extraction_retry_rate,
        }
