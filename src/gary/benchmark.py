"""Benchmark harness — evaluate LLM model quality against a test corpus."""

from __future__ import annotations

import json
import re
import subprocess as _subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml


def _parse_numeric(value: str) -> float | None:
    """Strip currency symbols, suffixes, commas and parse to float."""
    cleaned = re.sub(r"[,$]", "", str(value))
    cleaned = re.sub(r"/(month|mo|year|yr|week|wk|day).*", "", cleaned)
    cleaned = cleaned.strip()
    try:
        return float(cleaned)
    except (ValueError, TypeError):
        return None


def field_match(spec: dict, actual: object) -> bool:
    """Check if an actual extracted value matches an expected spec.

    Args:
        spec: Dict with 'value', 'match' (type), and optional 'synonyms'.
        actual: The value extracted by the model.

    Returns:
        True if the actual value matches per the spec's match type.
    """
    if actual is None:
        return False

    match_type = spec.get("match", "string")
    expected = spec["value"]
    actual_str = str(actual).strip()

    if match_type == "numeric":
        expected_num = _parse_numeric(expected)
        actual_num = _parse_numeric(actual_str)
        if expected_num is None or actual_num is None:
            return False
        return abs(expected_num - actual_num) < 0.01

    elif match_type == "string":
        return expected.lower().strip() in actual_str.lower()

    elif match_type == "enum":
        actual_lower = actual_str.lower()
        if expected.lower() == actual_lower:
            return True
        synonyms = spec.get("synonyms", [])
        return any(s.lower() == actual_lower for s in synonyms)

    return expected == actual_str


VALID_SKILLS = {"subscription", "prescription", "task", "note", "guide", "howto", "recipe", "order"}


def classify_failure_mode(
    expected: str,
    actual: str,
    raw_response: str,
    valid_skills: list[str] | None = None,
    confidence_threshold: float = 0.5,
) -> str:
    """Classify how an entry failed (or succeeded).

    Args:
        expected: Expected skill name.
        actual: Actual skill from the router.
        raw_response: Raw text from the LLM before parsing.
        valid_skills: Set of valid skill names. Defaults to VALID_SKILLS.
        confidence_threshold: Below this = low confidence fallback.

    Returns:
        One of: correct, correct_json_wrong_skill, invalid_json, json_with_wrapping,
        hallucinated_skill, empty_or_garbage, thinking_contamination, fallback_low_confidence.
    """
    if expected == actual:
        return "correct"

    skills = set(valid_skills) if valid_skills else VALID_SKILLS
    raw = raw_response.strip()

    if not raw:
        return "empty_or_garbage"

    if "<|think|>" in raw or "<think>" in raw:
        return "thinking_contamination"

    json_start = raw.find("{")
    json_end = raw.rfind("}")

    if json_start == -1 or json_end <= json_start:
        return "invalid_json"

    has_wrapping = json_start > 0 and (
        "```" in raw[:json_start] or raw[:json_start].strip()
    )

    try:
        data = json.loads(raw[json_start : json_end + 1])
    except json.JSONDecodeError:
        return "invalid_json"

    parsed_skill = data.get("skill", "")
    parsed_confidence = float(data.get("confidence", 0))

    if parsed_skill and parsed_skill not in skills:
        return "hallucinated_skill"

    if parsed_confidence < confidence_threshold and actual == "note" and expected != "note":
        return "fallback_low_confidence"

    if has_wrapping:
        return "json_with_wrapping"

    return "correct_json_wrong_skill"


class SensitivityMatrix:
    """5x5 confusion matrix for sensitivity level predictions."""

    def __init__(self) -> None:
        self.matrix: list[list[int]] = [[0] * 5 for _ in range(5)]
        self.over_classified = 0
        self.under_classified = 0
        self.exact_matches = 0

    def record(self, expected: int, predicted: int) -> None:
        """Record one prediction. Levels are 1-5."""
        if 1 <= expected <= 5 and 1 <= predicted <= 5:
            self.matrix[expected - 1][predicted - 1] += 1
            if predicted > expected:
                self.over_classified += 1
            elif predicted < expected:
                self.under_classified += 1
            else:
                self.exact_matches += 1

    @property
    def bias(self) -> str:
        if self.over_classified > self.under_classified:
            return "conservative"
        elif self.under_classified > self.over_classified:
            return "permissive"
        return "balanced"

    def format(self) -> str:
        lines = ["Sensitivity Confusion Matrix:"]
        lines.append("             Predicted ->")
        lines.append("Expected      1    2    3    4    5")
        for i in range(5):
            row = "    " + str(i + 1) + "    "
            row += "".join(f"{self.matrix[i][j]:5d}" for j in range(5))
            lines.append(row)
        lines.append("")
        lines.append(
            f"Over-classified: {self.over_classified}  "
            f"Under-classified: {self.under_classified}  "
            f"Exact: {self.exact_matches}"
        )
        lines.append(f"Bias: {self.bias}")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {
            "matrix": self.matrix,
            "over_classified": self.over_classified,
            "under_classified": self.under_classified,
            "exact_matches": self.exact_matches,
            "bias": self.bias,
        }


CORPUS_PATH = Path(__file__).parent.parent.parent / "tests" / "benchmark_corpus.yaml"
RESULTS_DIR = Path.home() / ".gary" / "benchmarks"


@dataclass
class EntryResult:
    """Result of benchmarking a single corpus entry."""

    index: int
    text: str
    tier: str
    expected_skill: str | None
    actual_skill: str | None
    skill_correct: bool | None
    expected_fields: dict | None
    field_results: dict | None
    extraction_accuracy: float | None
    json_first_try: bool | None
    expected_sensitivity: int | None
    actual_sensitivity: int | None
    sensitivity_correct: bool | None
    latency_ms: int = 0
    failure_mode: str | None = None
    raw_response: str | None = None
    agreement_rate: float | None = None
    all_runs: list[str] | None = None


@dataclass
class BenchmarkResult:
    """Aggregate results for one model run."""

    model: str
    entries: list[EntryResult] = field(default_factory=list)
    total_time_ms: int = 0

    @property
    def skill_entries(self) -> list[EntryResult]:
        return [e for e in self.entries if e.expected_skill is not None and e.tier != "injection"]

    @property
    def classification_accuracy(self) -> float:
        entries = self.skill_entries
        if not entries:
            return 0.0
        return sum(1 for e in entries if e.skill_correct) / len(entries)

    @property
    def fallback_rate(self) -> float:
        entries = self.skill_entries
        if not entries:
            return 0.0
        fallbacks = sum(
            1 for e in entries if e.actual_skill == "note" and e.expected_skill != "note"
        )
        return fallbacks / len(entries)

    @property
    def extraction_entries(self) -> list[EntryResult]:
        return [e for e in self.entries if e.expected_fields and e.tier != "injection"]

    @property
    def extraction_accuracy(self) -> float:
        entries = self.extraction_entries
        if not entries:
            return 0.0
        return sum(e.extraction_accuracy or 0 for e in entries) / len(entries)

    @property
    def json_compliance(self) -> float:
        entries = [e for e in self.entries if e.json_first_try is not None and e.tier != "injection"]
        if not entries:
            return 0.0
        return sum(1 for e in entries if e.json_first_try) / len(entries)

    @property
    def sensitivity_entries(self) -> list[EntryResult]:
        return [e for e in self.entries if e.expected_sensitivity is not None and e.tier != "injection"]

    @property
    def sensitivity_accuracy(self) -> float:
        entries = self.sensitivity_entries
        if not entries:
            return 0.0
        return sum(1 for e in entries if e.sensitivity_correct) / len(entries)

    @property
    def avg_latency_ms(self) -> int:
        if not self.entries:
            return 0
        return sum(e.latency_ms for e in self.entries) // len(self.entries)

    @property
    def latency_by_tier(self) -> dict[str, int]:
        from collections import defaultdict
        tier_times: dict[str, list[int]] = defaultdict(list)
        for e in self.entries:
            if e.latency_ms > 0:
                tier_times[e.tier].append(e.latency_ms)
        return {tier: sum(times) // len(times) for tier, times in tier_times.items() if times}


def collect_metadata(model: str, runs_per_entry: int, prompt_style: str, corpus_entry_count: int) -> dict:
    """Collect environment and run metadata for reproducibility."""
    from gary.hardware import detect_hardware_info
    hw = detect_hardware_info()

    ollama_version = "unknown"
    try:
        result = _subprocess.run(["ollama", "--version"], capture_output=True, text=True)
        ollama_version = result.stdout.strip().split()[-1] if result.stdout else "unknown"
    except (OSError, IndexError):
        pass

    model_hash = "unknown"
    try:
        result = _subprocess.run(["ollama", "show", model], capture_output=True, text=True)
        for line in result.stdout.splitlines():
            if "digest" in line.lower() or "sha256" in line.lower():
                model_hash = line.strip()
                break
    except OSError:
        pass

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "hardware": hw,
        "ollama_version": ollama_version,
        "model": model,
        "model_hash": model_hash,
        "settings": {
            "temperature": 0,
            "runs_per_entry": runs_per_entry,
            "warmup_prompts": 2,
            "prompt_style": prompt_style,
        },
        "corpus_version": "2.0",
        "corpus_entries": corpus_entry_count,
    }


def load_corpus(path: Path | None = None) -> list[dict]:
    """Load the benchmark corpus from YAML."""
    corpus_path = path or CORPUS_PATH
    with open(corpus_path, encoding="utf-8") as f:
        return yaml.safe_load(f)


async def run_benchmark(model: str, corpus: list[dict], runs_per_entry: int = 1, prompt_style: str = "default") -> BenchmarkResult:
    """Run the benchmark corpus against a model via live ollama.

    Args:
        model: Ollama model tag (e.g., "llama3", "gemma4:e4b").
        corpus: List of corpus entries.
        runs_per_entry: Number of runs per entry for majority voting (default 1).
        prompt_style: Prompt style variant to use (default "default").

    Returns:
        BenchmarkResult with per-entry and aggregate results.
    """
    from gary.llm import LLMClient
    from gary.providers.ollama import OllamaProvider
    from gary.skills.router import SkillRouter

    provider = OllamaProvider(model=model, prompt_style=prompt_style, temperature=0)
    client = LLMClient(provider=provider)
    router = SkillRouter(client)

    # Verify model is available before starting
    if not await provider.is_available():
        raise RuntimeError(
            f"Model '{model}' is not available. Is ollama running? "
            f"Try: ollama pull {model}"
        )

    # Warmup — use the same endpoint the benchmark will use
    for i in range(2):
        try:
            if prompt_style in ("system-prompt", "tool-calling"):
                await provider._chat("You are a helpful assistant.", "Respond with OK")
            else:
                await provider._post("Respond with OK")
        except Exception as exc:
            if i == 1:  # Second warmup also failed — model is not working
                raise RuntimeError(
                    f"Model '{model}' failed warmup after 2 attempts: {exc}"
                )

    result = BenchmarkResult(model=model)
    start_total = time.monotonic()

    for i, entry in enumerate(corpus):
        text = entry.get("text", "")
        tier = entry.get("tier", "unknown")
        expected_skill = entry.get("expected_skill")
        expected_fields = entry.get("expected_fields")
        expected_sensitivity = entry.get("expected_sensitivity")

        er = EntryResult(
            index=i,
            text=text[:80],
            tier=tier,
            expected_skill=expected_skill,
            actual_skill=None,
            skill_correct=None,
            expected_fields=expected_fields,
            field_results=None,
            extraction_accuracy=None,
            json_first_try=None,
            expected_sensitivity=expected_sensitivity,
            actual_sensitivity=None,
            sensitivity_correct=None,
        )

        # Skip empty text
        if not text.strip():
            er.actual_skill = "note"
            er.skill_correct = expected_skill == "note" if expected_skill else None
            result.entries.append(er)
            continue

        start = time.monotonic()

        # Classification + extraction via the real skill router
        if expected_skill is not None:
            if runs_per_entry > 1:
                run_results = []
                run_skill_results = []  # store (skill_name, SkillResult) pairs
                for _ in range(runs_per_entry):
                    try:
                        sr = await router.route(text)
                        run_results.append(sr.entry_type)
                        run_skill_results.append((sr.entry_type, sr))
                    except Exception:
                        run_results.append("error")
                from collections import Counter
                counts = Counter(run_results)
                # Tie-breaking: if tied, fall back to "note" (safe default)
                top_count = counts.most_common(1)[0][1]
                winners = [s for s, c in counts.items() if c == top_count]
                majority = winners[0] if len(winners) == 1 else "note"
                er.actual_skill = majority
                er.skill_correct = majority == expected_skill
                er.agreement_rate = counts[majority] / len(run_results)
                er.all_runs = run_results
                # JSON compliance: check if the first run produced a valid classification
                er.json_first_try = run_results[0] != "error" if run_results else False

                # Extraction: use the last run that matched the majority skill
                majority_result = None
                for skill_name, sr in reversed(run_skill_results):
                    if skill_name == majority:
                        majority_result = sr
                        break
                if expected_fields and majority_result and majority_result.structured:
                    field_results = {}
                    for fname, fspec in expected_fields.items():
                        actual_val = majority_result.structured.get(fname)
                        field_results[fname] = field_match(fspec, actual_val)
                    er.field_results = field_results
                    correct_fields = sum(1 for v in field_results.values() if v)
                    er.extraction_accuracy = (
                        correct_fields / len(field_results) if field_results else 0.0
                    )
            else:
                # Single run (existing logic)
                try:
                    skill_result = await router.route(text)
                    er.actual_skill = skill_result.entry_type
                    er.skill_correct = er.actual_skill == expected_skill
                    er.json_first_try = skill_result.classification_confidence > 0

                    if expected_fields and skill_result.structured:
                        field_results = {}
                        for fname, fspec in expected_fields.items():
                            actual_val = skill_result.structured.get(fname)
                            field_results[fname] = field_match(fspec, actual_val)
                        er.field_results = field_results
                        correct_fields = sum(1 for v in field_results.values() if v)
                        er.extraction_accuracy = (
                            correct_fields / len(field_results) if field_results else 0.0
                        )
                except Exception:
                    er.actual_skill = "error"
                    er.skill_correct = False
                    er.json_first_try = False

        # Sensitivity classification via direct provider call
        if expected_sensitivity is not None:
            try:
                sensitivity_instruction = (
                    "Classify whether this text contains sensitive personal information.\n"
                    "Sensitive = financial (account numbers, income, card details), "
                    "health/medical,\n"
                    "passwords/credentials, legal, sexual, or private relationships.\n"
                    'Respond with JSON: '
                    '{"sensitive": true/false, "reason": "brief explanation", "level": 1-5}'
                )
                if prompt_style in ("system-prompt", "tool-calling"):
                    raw = await provider._chat(sensitivity_instruction, f'Text: "{text}"')
                else:
                    full_prompt = f'{sensitivity_instruction}\n\nText: "{text}"'
                    resp = await provider._post(full_prompt)
                    raw = resp.get("response", "")
                json_start = raw.find("{")
                json_end = raw.rfind("}")
                if json_start != -1 and json_end > json_start:
                    data = json.loads(raw[json_start : json_end + 1])
                    er.actual_sensitivity = int(data.get("level", 1))
                    er.sensitivity_correct = er.actual_sensitivity == expected_sensitivity
                else:
                    er.actual_sensitivity = 0
                    er.sensitivity_correct = False
            except Exception:
                er.actual_sensitivity = 0
                er.sensitivity_correct = False

        er.latency_ms = int((time.monotonic() - start) * 1000)
        result.entries.append(er)

    result.total_time_ms = int((time.monotonic() - start_total) * 1000)
    return result


def load_results(path: Path) -> BenchmarkResult:
    """Load benchmark results from a JSON file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    model_name = data["models"][0] if "models" in data else "unknown"
    model_data = data.get("results", {}).get(model_name, {})
    result = BenchmarkResult(model=model_name)
    for e in model_data.get("per_entry", []):
        result.entries.append(EntryResult(
            index=e["index"], text=e["text"], tier=e.get("tier", "unknown"),
            expected_skill=e.get("expected_skill"), actual_skill=e.get("actual_skill"),
            skill_correct=e.get("skill_correct"), expected_fields=e.get("expected_fields"),
            field_results=e.get("field_results"), extraction_accuracy=e.get("extraction_accuracy"),
            json_first_try=e.get("json_first_try"),
            expected_sensitivity=e.get("expected_sensitivity"),
            actual_sensitivity=e.get("actual_sensitivity"),
            sensitivity_correct=e.get("sensitivity_correct"),
            latency_ms=e.get("latency_ms", 0),
            failure_mode=e.get("failure_mode"),
            agreement_rate=e.get("agreement_rate"),
        ))
    return result


def format_single(result: BenchmarkResult) -> str:
    """Format results for a single model run."""
    skill_entries = result.skill_entries
    extract_entries = result.extraction_entries
    sens_entries = result.sensitivity_entries
    json_entries = [e for e in result.entries if e.json_first_try is not None and e.tier != "injection"]

    skill_correct = sum(1 for e in skill_entries if e.skill_correct)
    extract_correct = sum(
        1 for e in extract_entries if (e.extraction_accuracy or 0) == 1.0
    )
    fallbacks = sum(
        1 for e in skill_entries if e.actual_skill == "note" and e.expected_skill != "note"
    )
    json_ok = sum(1 for e in json_entries if e.json_first_try)
    sens_correct = sum(1 for e in sens_entries if e.sensitivity_correct)

    lines = [
        f"Gary Benchmark — {len(result.entries)} test cases (model: {result.model})",
        "",
        f"Classification:            {skill_correct}/{len(skill_entries)} ({result.classification_accuracy:.0%})",
        f"Extraction accuracy:       {extract_correct}/{len(extract_entries)} ({result.extraction_accuracy:.0%})",
        f"Fallback-to-note:          {fallbacks}/{len(skill_entries)} ({result.fallback_rate:.0%})",
        f"JSON compliance (1st try): {json_ok}/{len(json_entries)} ({result.json_compliance:.0%})",
        f"Sensitivity accuracy:      {sens_correct}/{len(sens_entries)} ({result.sensitivity_accuracy:.0%})",
        f"Avg latency:               {result.avg_latency_ms}ms",
    ]

    # Per-tier latency
    latency_by_tier = result.latency_by_tier
    if latency_by_tier:
        lines.append("")
        lines.append("Latency by tier:")
        for tier, avg_ms in sorted(latency_by_tier.items()):
            lines.append(f"  {tier}: {avg_ms}ms")

    # Agreement rate summary (only shown for multi-run)
    entries_with_agreement = [e for e in result.entries if e.agreement_rate is not None]
    if entries_with_agreement:
        avg_agreement = sum(e.agreement_rate for e in entries_with_agreement) / len(entries_with_agreement)
        lines.append("")
        lines.append(f"Avg agreement rate:        {avg_agreement:.0%} ({len(entries_with_agreement)} entries)")

    mismatches = [
        e
        for e in result.entries
        if e.skill_correct is False or e.sensitivity_correct is False
    ]
    if mismatches:
        lines.append("")
        lines.append("Mismatches:")
        for e in mismatches:
            if e.skill_correct is False:
                agreement_note = f" [agreement: {e.agreement_rate:.0%}]" if e.agreement_rate is not None else ""
                lines.append(
                    f'  [{e.index}] "{e.text}" — expected: {e.expected_skill}, got: {e.actual_skill}{agreement_note}'
                )
            if e.sensitivity_correct is False:
                lines.append(
                    f'  [{e.index}] "{e.text}" — expected level: {e.expected_sensitivity}, got: {e.actual_sensitivity}'
                )

    return "\n".join(lines)


def format_compare(results: list[BenchmarkResult]) -> str:
    """Format side-by-side comparison of multiple model runs."""
    names = [r.model for r in results]
    col_width = max(len(n) for n in names) + 4

    header = f"Gary Benchmark — {len(results[0].entries)} test cases\n"
    header += "\n" + " " * 28 + "".join(n.ljust(col_width) for n in names)

    def _row(label: str, values: list[str]) -> str:
        return f"{label:<28}" + "".join(v.ljust(col_width) for v in values)

    lines = [header, ""]

    # Classification
    vals = []
    for r in results:
        se = r.skill_entries
        correct = sum(1 for e in se if e.skill_correct)
        vals.append(f"{correct}/{len(se)} ({r.classification_accuracy:.0%})")
    lines.append(_row("Classification:", vals))

    # Extraction
    vals = []
    for r in results:
        ee = r.extraction_entries
        correct = sum(1 for e in ee if (e.extraction_accuracy or 0) == 1.0)
        vals.append(f"{correct}/{len(ee)} ({r.extraction_accuracy:.0%})")
    lines.append(_row("Extraction accuracy:", vals))

    # Fallback
    vals = []
    for r in results:
        se = r.skill_entries
        fb = sum(
            1 for e in se if e.actual_skill == "note" and e.expected_skill != "note"
        )
        vals.append(f"{fb}/{len(se)} ({r.fallback_rate:.0%})")
    lines.append(_row("Fallback-to-note:", vals))

    # JSON compliance
    vals = []
    for r in results:
        je = [e for e in r.entries if e.json_first_try is not None and e.tier != "injection"]
        ok = sum(1 for e in je if e.json_first_try)
        vals.append(f"{ok}/{len(je)} ({r.json_compliance:.0%})")
    lines.append(_row("JSON compliance (1st try):", vals))

    # Sensitivity
    vals = []
    for r in results:
        se = r.sensitivity_entries
        correct = sum(1 for e in se if e.sensitivity_correct)
        vals.append(f"{correct}/{len(se)} ({r.sensitivity_accuracy:.0%})")
    lines.append(_row("Sensitivity accuracy:", vals))

    # Latency
    vals = [f"{r.avg_latency_ms}ms" for r in results]
    lines.append(_row("Avg latency:", vals))

    # Per-tier latency (for each model)
    all_tiers = set()
    for r in results:
        all_tiers.update(r.latency_by_tier.keys())
    if all_tiers:
        lines.append("")
        lines.append("Latency by tier:")
        for tier in sorted(all_tiers):
            vals = []
            for r in results:
                avg_ms = r.latency_by_tier.get(tier)
                vals.append(f"{avg_ms}ms" if avg_ms is not None else "n/a")
            lines.append(_row(f"  {tier}:", vals))

    # Agreement rate (only shown when multi-run data is present)
    any_agreement = any(
        any(e.agreement_rate is not None for e in r.entries)
        for r in results
    )
    if any_agreement:
        vals = []
        for r in results:
            entries_with_agreement = [e for e in r.entries if e.agreement_rate is not None]
            if entries_with_agreement:
                avg = sum(e.agreement_rate for e in entries_with_agreement) / len(entries_with_agreement)
                vals.append(f"{avg:.0%}")
            else:
                vals.append("n/a")
        lines.append(_row("Avg agreement rate:", vals))

    # Differences (only for 2-model comparison)
    if len(results) == 2:
        r1, r2 = results
        if len(r1.entries) != len(r2.entries):
            lines.append(f"\nWarning: entry count mismatch ({len(r1.entries)} vs {len(r2.entries)})")
        diffs = []
        for e1, e2 in zip(r1.entries, r2.entries):
            if e1.skill_correct != e2.skill_correct and e1.expected_skill:
                mark1 = "✓" if e1.skill_correct else e1.actual_skill
                mark2 = "✓" if e2.skill_correct else e2.actual_skill
                diffs.append(
                    f'  [{e1.index}] "{e1.text}" — expected: {e1.expected_skill} | '
                    f"{r1.model}: {mark1} | {r2.model}: {mark2}"
                )
        if diffs:
            lines.append("")
            lines.append("Differences:")
            lines.extend(diffs)

    return "\n".join(lines)


def save_results(results: list[BenchmarkResult], metadata: dict | None = None, path: Path | None = None) -> Path:
    """Save benchmark results to JSON file."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    models_str = "-vs-".join(r.model.replace(":", "_") for r in results)
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    filename = f"{timestamp}-{models_str}.json"
    out_path = path or (RESULTS_DIR / filename)

    data: dict = {
        "timestamp": timestamp,
        "models": [r.model for r in results],
        "corpus_version": "2.0",
        "results": {},
    }

    if metadata is not None:
        data["metadata"] = metadata

    for r in results:
        data["results"][r.model] = {
            "classification_accuracy": r.classification_accuracy,
            "extraction_accuracy": r.extraction_accuracy,
            "fallback_rate": r.fallback_rate,
            "json_compliance": r.json_compliance,
            "sensitivity_accuracy": r.sensitivity_accuracy,
            "avg_latency_ms": r.avg_latency_ms,
            "latency_by_tier": r.latency_by_tier,
            "per_entry": [
                {
                    "index": e.index,
                    "text": e.text,
                    "tier": e.tier,
                    "expected_skill": e.expected_skill,
                    "actual_skill": e.actual_skill,
                    "skill_correct": e.skill_correct,
                    "field_results": e.field_results,
                    "expected_sensitivity": e.expected_sensitivity,
                    "actual_sensitivity": e.actual_sensitivity,
                    "sensitivity_correct": e.sensitivity_correct,
                    "latency_ms": e.latency_ms,
                    "failure_mode": e.failure_mode,
                    "agreement_rate": e.agreement_rate,
                    "expected_fields": e.expected_fields,
                    "extraction_accuracy": e.extraction_accuracy,
                    "all_runs": e.all_runs,
                }
                for e in r.entries
            ],
        }

    out_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return out_path
