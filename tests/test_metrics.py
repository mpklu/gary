import pytest

from gary.metrics import MetricsTracker


def test_record_classification():
    """Test recording classification events."""
    tracker = MetricsTracker()

    # Record two classifications: one without fallback, one with fallback
    tracker.record_classification(skill="intent", confidence=0.95, fell_back=False)
    tracker.record_classification(skill="intent", confidence=0.50, fell_back=True)

    summary = tracker.summary()

    assert summary["total_classifications"] == 2
    assert summary["fallback_count"] == 1
    assert summary["fallback_rate"] == 0.5


def test_record_extraction():
    """Test recording extraction events."""
    tracker = MetricsTracker()

    # Record three extractions: 2 successful (one retried, one not), 1 failed
    tracker.record_extraction(success=True, retried=False)
    tracker.record_extraction(success=True, retried=True)
    tracker.record_extraction(success=False, retried=True)

    summary = tracker.summary()

    assert summary["total_extractions"] == 3
    assert summary["extraction_success_rate"] == pytest.approx(2 / 3)
    assert summary["extraction_retry_rate"] == pytest.approx(2 / 3)


def test_empty_summary():
    """Test summary with no recorded events."""
    tracker = MetricsTracker()

    summary = tracker.summary()

    assert summary["total_classifications"] == 0
    assert summary["fallback_count"] == 0
    assert summary["fallback_rate"] == 0.0
    assert summary["total_extractions"] == 0
    assert summary["extraction_success_rate"] == 0.0
    assert summary["extraction_retry_rate"] == 0.0
