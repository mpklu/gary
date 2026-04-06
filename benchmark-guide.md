# Benchmark Guide

Here's the step-by-step guide. Run these from your terminal (not inside this session).

## Step 1: Stop the running daemon

```bash
gary stop
```

## Step 2: Reset data (since you're on a dev build)

```bash
gary reset -y
```

## Step 3: Reinstall Gary with the new code

You're on the feature branch already, so:

```bash
uv sync --dev
```

## Step 4: Pull Gemma 4 E4B (recommended for 32 GB)

```bash
ollama pull gemma4:e4b
```

This is ~9.6 GB — will take a few minutes depending on your connection.

## Step 5: Run the setup wizard

```bash
gary setup
```

It should detect 32 GB RAM and recommend gemma4:e4b automatically. Accept the defaults.

## Step 6: Start the daemon

```bash
gary start
```

## Step 7: Quick smoke test

```bash
gary "Netflix renews on the 15th, $15.99/month"
gary "what subscriptions do I have?"
gary model
```

Verify: entry saves correctly, query works, model shows ollama (local).

## Step 8: Set the ollama model to Gemma 4

```bash
gary config llm gemma4:e4b
gary restart
```

## Step 9: Smoke test on Gemma 4

```bash
gary "Lisinopril 10mg, refill every 30 days from CVS"
gary "what medications am I taking?"
```

## Step 10: Run the benchmark

First against Llama 3 (baseline), then compare:

```bash
# Make sure llama3 is still pulled
ollama list

# Single model benchmark
gary benchmark --model llama3

# Side-by-side comparison (the real test)
gary benchmark --compare llama3 gemma4:e4b
```

This will take a few minutes per model (~50 entries x ~2-5s each). The compare output will show you exactly where Gemma 4 wins/loses.
