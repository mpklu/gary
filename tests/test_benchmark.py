"""Tests for benchmark field matching logic."""

from __future__ import annotations

from gary.benchmark import field_match, classify_failure_mode, SensitivityMatrix


class TestFieldMatchNumeric:
    def test_exact_float(self):
        assert field_match({"value": "15.99", "match": "numeric"}, "15.99") is True

    def test_with_dollar_sign(self):
        assert field_match({"value": "15.99", "match": "numeric"}, "$15.99") is True

    def test_with_per_month(self):
        assert field_match({"value": "15.99", "match": "numeric"}, "15.99/month") is True

    def test_with_dollar_and_suffix(self):
        assert field_match({"value": "15.99", "match": "numeric"}, "$15.99/mo") is True

    def test_integer_vs_float(self):
        assert field_match({"value": "120", "match": "numeric"}, "120.00") is True

    def test_with_commas(self):
        assert field_match({"value": "1500", "match": "numeric"}, "1,500") is True

    def test_mismatch(self):
        assert field_match({"value": "15.99", "match": "numeric"}, "9.99") is False

    def test_none_actual(self):
        assert field_match({"value": "15.99", "match": "numeric"}, None) is False


class TestFieldMatchString:
    def test_exact(self):
        assert field_match({"value": "Netflix", "match": "string"}, "Netflix") is True

    def test_case_insensitive(self):
        assert field_match({"value": "Netflix", "match": "string"}, "netflix") is True

    def test_whitespace(self):
        assert field_match({"value": "Netflix", "match": "string"}, " Netflix ") is True

    def test_substring(self):
        assert field_match({"value": "Netflix", "match": "string"}, "Netflix Premium") is True

    def test_mismatch(self):
        assert field_match({"value": "Netflix", "match": "string"}, "Hulu") is False

    def test_none_actual(self):
        assert field_match({"value": "Netflix", "match": "string"}, None) is False


class TestFieldMatchEnum:
    def test_exact_value(self):
        spec = {"value": "monthly", "match": "enum", "synonyms": ["every month", "per month"]}
        assert field_match(spec, "monthly") is True

    def test_synonym(self):
        spec = {"value": "monthly", "match": "enum", "synonyms": ["every month", "per month"]}
        assert field_match(spec, "every month") is True

    def test_case_insensitive_synonym(self):
        spec = {"value": "monthly", "match": "enum", "synonyms": ["every month"]}
        assert field_match(spec, "Every Month") is True

    def test_no_match(self):
        spec = {"value": "monthly", "match": "enum", "synonyms": ["every month"]}
        assert field_match(spec, "weekly") is False

    def test_no_synonyms(self):
        spec = {"value": "monthly", "match": "enum"}
        assert field_match(spec, "monthly") is True

    def test_none_actual(self):
        spec = {"value": "monthly", "match": "enum"}
        assert field_match(spec, None) is False


class TestClassifyFailureMode:
    def test_correct(self):
        assert classify_failure_mode(
            expected="subscription", actual="subscription",
            raw_response='{"skill":"subscription","confidence":0.9}'
        ) == "correct"

    def test_correct_json_wrong_skill(self):
        assert classify_failure_mode(
            expected="subscription", actual="note",
            raw_response='{"skill":"note","confidence":0.8}'
        ) == "correct_json_wrong_skill"

    def test_invalid_json_no_braces(self):
        assert classify_failure_mode(
            expected="subscription", actual="note",
            raw_response="I think this is a subscription"
        ) == "invalid_json"

    def test_invalid_json_bad_parse(self):
        assert classify_failure_mode(
            expected="subscription", actual="note",
            raw_response="{not valid json}"
        ) == "invalid_json"

    def test_json_with_wrapping(self):
        assert classify_failure_mode(
            expected="subscription", actual="note",
            raw_response='Here is the result:\n```json\n{"skill":"note","confidence":0.5}\n```'
        ) == "json_with_wrapping"

    def test_hallucinated_skill(self):
        assert classify_failure_mode(
            expected="subscription", actual="note",
            raw_response='{"skill":"shopping","confidence":0.9}',
            valid_skills=["subscription", "prescription", "task", "note"]
        ) == "hallucinated_skill"

    def test_empty_or_garbage(self):
        assert classify_failure_mode(
            expected="subscription", actual="note", raw_response=""
        ) == "empty_or_garbage"

    def test_thinking_contamination(self):
        assert classify_failure_mode(
            expected="subscription", actual="note",
            raw_response='<|think|>Let me think...<|/think|>{"skill":"note","confidence":0.3}'
        ) == "thinking_contamination"

    def test_fallback_low_confidence(self):
        assert classify_failure_mode(
            expected="subscription", actual="note",
            raw_response='{"skill":"subscription","confidence":0.2}',
            confidence_threshold=0.5
        ) == "fallback_low_confidence"


class TestSensitivityMatrix:
    def test_empty(self):
        m = SensitivityMatrix()
        assert m.exact_matches == 0
        assert m.over_classified == 0
        assert m.under_classified == 0
        assert m.bias == "balanced"

    def test_exact_match(self):
        m = SensitivityMatrix()
        m.record(expected=3, predicted=3)
        assert m.exact_matches == 1
        assert m.matrix[2][2] == 1

    def test_over_classification(self):
        m = SensitivityMatrix()
        m.record(expected=1, predicted=3)
        assert m.over_classified == 1
        assert m.bias == "conservative"

    def test_under_classification(self):
        m = SensitivityMatrix()
        m.record(expected=4, predicted=2)
        assert m.under_classified == 1
        assert m.bias == "permissive"

    def test_multiple_records(self):
        m = SensitivityMatrix()
        m.record(expected=1, predicted=1)
        m.record(expected=3, predicted=4)
        m.record(expected=5, predicted=5)
        assert m.exact_matches == 2
        assert m.over_classified == 1
        assert m.under_classified == 0
        assert m.bias == "conservative"

    def test_format_output(self):
        m = SensitivityMatrix()
        m.record(expected=1, predicted=1)
        m.record(expected=3, predicted=4)
        m.record(expected=5, predicted=5)
        output = m.format()
        assert "Predicted" in output
        assert "Expected" in output
        assert "Over-classified: 1" in output
        assert "conservative" in output

    def test_to_dict(self):
        m = SensitivityMatrix()
        m.record(expected=2, predicted=3)
        d = m.to_dict()
        assert d["over_classified"] == 1
        assert d["bias"] == "conservative"
        assert len(d["matrix"]) == 5
        assert len(d["matrix"][0]) == 5

    def test_out_of_range_ignored(self):
        m = SensitivityMatrix()
        m.record(expected=0, predicted=6)
        assert m.exact_matches == 0
        assert m.over_classified == 0


class TestMajorityVoting:
    def test_unanimous(self):
        from collections import Counter
        runs = ["subscription", "subscription", "subscription"]
        counts = Counter(runs)
        majority = counts.most_common(1)[0][0]
        agreement = counts[majority] / len(runs)
        assert majority == "subscription"
        assert agreement == 1.0

    def test_two_thirds(self):
        from collections import Counter
        runs = ["subscription", "note", "subscription"]
        counts = Counter(runs)
        majority = counts.most_common(1)[0][0]
        agreement = counts[majority] / len(runs)
        assert majority == "subscription"
        assert abs(agreement - 0.667) < 0.01
