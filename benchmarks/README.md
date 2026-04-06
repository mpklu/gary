# Benchmark Results

Raw JSON results from the Gary LLM model comparison (2026-04-05/06).

## Directories

- **`valid/`** — Results from the corrected benchmark harness. Cite these.
- **`invalidated/`** — Results from earlier harness versions with known bugs (prompt_style wiring, temperature, extraction). Kept for audit trail. Do not cite.

## Valid Runs

| File | Model | Style | Key result |
|------|-------|-------|-----------|
| `run1v2-llama3-3x.json` | Llama 3 8B | default | 46% classify, 4.4s |
| `run1v3-llama3-3x.json` | Llama 3 8B (re-pulled) | default | 38% classify — model drift finding |
| `run2-gemma4e4b-3x.json` | Gemma 4 E4B | default | 58% classify, 32% fallback |
| `run3v2-gemma4e4b-system-prompt-3x.json` | Gemma 4 E4B | system-prompt | 70% classify, 8.8s |
| `run4v2-gemma4e4b-tool-calling-3x.json` | Gemma 4 E4B | tool-calling | 76% classify, 33s |
| `run5v2-gemma4e2b-3x.json` | Gemma 4 E2B | default | 38% classify, too small |
| `run6-mistral-3x.json` | Mistral 7B | default | 78% classify, 0/6 injection |
| `run7-phi4mini-3x.json` | Phi-4 Mini 3.8B | default | 36% classify, too small |

## Methodology

- 3-run majority voting per entry
- Temperature: 0 (pinned)
- Corpus: v2.0, 72 entries across 5 tiers (clean, ambiguous, edge, sensitivity, injection)
- Hardware: MacBook Pro M1 Pro, 32 GB RAM
- Ollama version: 0.20.2

## Model Hashes (pulled 2026-04-05)

| Model | Quantization | Context | SHA256 (truncated) |
|-------|-------------|---------|-------------------|
| llama3 | Q4_0 | 8K | `6a0746a1ec1a...` |
| gemma4:e4b | Q4_K_M | 128K | `4c27e0f5b5ad...` |
| gemma4:e2b | Q4_K_M | 128K | `4e30e2665218...` |
| mistral | Q4_K_M | 32K | `f5074b1221da...` |
| phi4-mini | Q4_K_M | 128K | `3c168af1dea0...` |

## How to Reproduce

### Prerequisites

```bash
# Clone the repo and install dependencies
git clone <repo-url>
cd garycli
uv sync --dev

# Install ollama (if not already installed)
# https://ollama.com/download

# Pull the models you want to test
ollama pull llama3
ollama pull gemma4:e4b
ollama pull gemma4:e2b
ollama pull mistral
ollama pull phi4-mini
```

### Step 1: Run the baseline (Llama 3, default prompts)

```bash
uv run gary benchmark --model llama3 --runs 3 --out ~/.gary/benchmarks/llama3-default.json
```

### Step 2: Run Gemma 4 E4B with default prompts

```bash
uv run gary benchmark --model gemma4:e4b --runs 3 --out ~/.gary/benchmarks/gemma4e4b-default.json
```

### Step 3: Run Gemma 4 E4B with system prompts (the key experiment)

```bash
uv run gary benchmark --model gemma4:e4b --runs 3 --prompt-style system-prompt --out ~/.gary/benchmarks/gemma4e4b-system.json
```

### Step 4: Run Gemma 4 E4B with tool calling

```bash
uv run gary benchmark --model gemma4:e4b --runs 3 --prompt-style tool-calling --out ~/.gary/benchmarks/gemma4e4b-tools.json
```

### Step 5: Run the other models (default prompts)

```bash
uv run gary benchmark --model gemma4:e2b --runs 3 --out ~/.gary/benchmarks/gemma4e2b-default.json
uv run gary benchmark --model mistral --runs 3 --out ~/.gary/benchmarks/mistral-default.json
uv run gary benchmark --model phi4-mini --runs 3 --out ~/.gary/benchmarks/phi4mini-default.json
```

### Step 6: Compare any two results offline

```bash
uv run gary benchmark --compare-files ~/.gary/benchmarks/llama3-default.json ~/.gary/benchmarks/gemma4e4b-system.json
```

### Tips

- **One model at a time.** Ollama loads models into RAM. Running a benchmark while another model is loaded can cause the target model to fail silently or return garbage results. Wait for `ollama ps` to show only your target model.
- **Don't re-pull models mid-benchmark.** Model tags are mutable — `ollama pull llama3` can give you different weights months apart. Pull all models once before starting, and record hashes with `ollama show <model>`.
- **Each run takes 5-30 minutes** depending on the model. Gemma 4 E4B with tool calling is the slowest (~30 min for 72 entries x 3 runs). Llama 3 is the fastest (~5 min).
- **Custom corpus.** To use your own test entries: `uv run gary benchmark --model llama3 --corpus my-corpus.yaml --runs 3`

### Benchmark CLI Reference

```bash
uv run gary benchmark                                    # run against current default model
uv run gary benchmark --model <name>                     # specific model
uv run gary benchmark --runs 3                           # 3 runs per entry, majority vote
uv run gary benchmark --prompt-style system-prompt        # use /api/chat with system messages
uv run gary benchmark --prompt-style tool-calling         # use /api/chat with tool schemas
uv run gary benchmark --out results.json                  # save to specific path
uv run gary benchmark --compare-files a.json b.json       # compare two saved results offline
uv run gary benchmark --corpus custom.yaml                # use a custom corpus file
```
