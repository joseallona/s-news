# Fine-tuning experiment: minimize rewriting latency via LoRA

## Goal

Lower `avg_seconds` (average wall-clock seconds per article) measured by direct
mlx inference on the 25-article bench fixture.

Run a full train+eval cycle with:
```
python experiments/finetune/train.py
```

The final output line is always:
```
avg_seconds: <float>
```

Lower is better. Reference points:
- Production baseline (7b, temp=0.7): **31.7s**
- Best prompt experiment (3b, temp=0.3): **19.4s**  ← target to beat

## What you may change

Only edit `experiments/finetune/train.py`. Do not touch other files.

### Primary knobs

| Variable | Default | Effect |
|---|---|---|
| `LORA_LAYERS` | 8 | Layers to adapt. More = more capacity but slower training. Try 4, 8, 16, 32. |
| `LEARNING_RATE` | 2e-4 | Too high → unstable. Too low → undertrained. Try 1e-4, 2e-4, 5e-4. |
| `ITERS` | 800 | Training steps. More = better fit but diminishing returns. |
| `BATCH_SIZE` | 2 | Increase if memory allows (up to 4). |
| `MAX_SEQ_LEN` | 1536 | Truncates long examples. Lowering speeds training but may degrade quality. |

### Secondary knobs (evaluation)

In the evaluation section of `train.py`:

| Variable | Default | Effect |
|---|---|---|
| `max_tokens` in `generate()` | 1024 | Cap output. Try 512, 768. |
| `temp` in `generate()` | 0.3 | Lower = more deterministic, often faster. Try 0.1, 0.3. |

### Data filtering

In the training loop, you can filter `articles` before building prompts:
```python
# Example: only train on articles under 600 words
articles = [a for a in all_articles if len(a['content_original'].split()) < 600]
```

This is already done in `export_data.py` (MIN_WORDS=100, MAX_WORDS=2000) but you
can further narrow the distribution in `train.py` by re-filtering at eval time.

## What NOT to change

- `experiments/finetune/export_data.py` — frozen data prep
- `experiments/finetune/data/` — fixed training set
- Any file outside `experiments/` — production is off-limits

## Hypotheses to try (in order of expected impact)

### Quality-focused (current priority)

1. **Fix train/eval prompt mismatch** — `export_data.py` builds user messages with the entity/number block (`Entidades: ...\nNúmeros: ...\n\n{content}`), but `eval_only.py` sends only the raw marked content. The model was trained to expect the block; omitting it at eval time is likely the biggest quality degrader. Fix: add spaCy extraction to `eval_only.py` and reconstruct the full user message.

2. **Filter training data to high-quality rewrites only** — some approved rewrites contain hallucinated facts and poor paraphrases (visible in train.jsonl). Add a `rewrite_score > 0.65` filter in the export step and re-export. Trains the model on better targets.

3. **Strip PUBLICIDAD noise from training data** — scraped content contains `PUBLICIDAD\n` artifact lines that appear in both originals and some rewrites. These teach the model to reproduce or react to noise. Add a pre-processing step to strip them before building training examples.

4. **Switch base model to Qwen2.5-7B-Instruct-4bit** — 3B has limited capacity for fluent Spanish journalistic prose; 7B is the production model for a reason. Slower to train (~2x) but quality ceiling is much higher.

5. **Increase ITERS to 800** — 200 is likely underfitting. The training loss of 1.292 at step 200 suggests the model hasn't converged. More steps let it internalize stylistic patteNorns.

6. **Increase LORA_LAYERS to 16** — adapting more transformer layers gives the model more capacity to reshape its output style without touching weights that handle factual recall.

7. **Lower LEARNING_RATE to 1e-4** — the current 2e-4 may be degrading base-model language quality (catastrophic forgetting of fluent Spanish). A more conservative rate preserves prose quality while still adapting style.

8. **Add bias variants as training examples** — each approved article has 4 rewrite variants (neutral, left, center, right) in the DB. Including all 4 quadruples training data and teaches the model richer stylistic range, which likely generalises to better neutral prose too.

9. **Increase MAX_SEQ_LEN to 3072** — some articles are truncated at 2560 tokens, teaching the model to produce incomplete outputs for longer articles. Raising the ceiling reduces truncation artifacts.

10. **Lower eval temperature to 0.1** — more deterministic decoding at inference reduces hallucination and drift from the learned patterns. No retraining needed; can be tested immediately on the existing adapter.

## Quality guardrail

After each run, spot-check that the rewrite output is not:
- Truncated mid-sentence
- Garbled or repetitive
- Empty

If any of the 25 bench articles produces a clearly broken rewrite, the config is disqualified
regardless of speed.

## Prerequisites (Mac host)

```bash
pip install mlx-lm
```

The `BASE_MODEL` is downloaded automatically from HuggingFace on first run (~2GB).
Training runs entirely on Apple Silicon (no GPU needed).
