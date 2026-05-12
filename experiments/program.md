# Experiment: Minimize rewriting latency

## Goal

Lower `avg_seconds` (average wall-clock seconds per article rewrite) as measured by `rewrite_bench.py`.

Run the benchmark with:
```
docker compose exec web python experiments/rewrite_bench.py
```

The final output line is always:
```
avg_seconds: <float>
```

Lower is better. Baseline (qwen2.5:7b, temperature 0.7, num_predict 1024): ~measured on first run.

## What you may change

Only edit `experiments/rewrite_bench.py`. Do not touch any other file.

Parameters exposed at the top of the file:

| Variable | Default | Effect |
|---|---|---|
| `OLLAMA_MODEL` | `qwen2.5:7b` | Default model for high-quote articles |
| `OLLAMA_MODEL_FAST` | `qwen2.5:3b` | Model for low-quote articles |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama endpoint |

Additional levers inside `rewriter/rewrite.py` that you can replicate/override inline:

| Knob | Location | Effect |
|---|---|---|
| `temperature` | `generate()` options dict | Lower = faster (less sampling diversity) |
| `num_predict` | `generate()` options dict | Cap on output tokens — main speed lever |
| `_FAST_QUOTE_THRESHOLD` | `_pick_model()` | Threshold for switching models |
| System prompt length | `_SYSTEM_PROMPT` | Longer prompt = more prefill latency |
| Bias line | `_BIAS_PROMPTS` | Omitting it saves tokens in the user message |

To override a rewriter constant without editing the source, redefine it after the import:

```python
import rewriter.rewrite as rw
rw._FAST_QUOTE_THRESHOLD = 3          # example: be more aggressive about 3b
```

Or patch the Ollama options by monkey-patching `rw.generate`:

```python
_orig_generate = rw.generate

def _fast_generate(content, entities, numbers, quotes, bias='neutral'):
    # Call _orig_generate but intercept the httpx call — or just call Ollama directly.
    ...

rw.generate = _fast_generate
```

## Quality guardrail

After each experiment, spot-check one output manually. A rewrite is acceptable if:
- It reads as fluent Spanish news prose
- Named entities from the original are present
- It is not a truncated or empty string

Do not sacrifice quality for speed to the point of empty or garbled output.

## What NOT to change

- `experiments/prepare.py` — fixed data prep
- `experiments/data/sample_articles.json` — fixed dataset (same across all runs)
- Any file outside `experiments/` — the production pipeline is off-limits

## Hypotheses to try (in order of expected impact)

1. Reduce `num_predict` from 1024 → 512 (articles rarely exceed 500 output tokens)
2. Force `qwen2.5:3b` for all articles regardless of quote count
3. Lower `temperature` from 0.7 → 0.3
4. Shorten the system prompt (remove the heading rule — it's enforced in post-processing anyway)
5. Strip the entity/number block from the user message (model already sees them in content)
6. Try a different model if available (e.g., `gemma3:4b`, `llama3.2:3b`)
do 