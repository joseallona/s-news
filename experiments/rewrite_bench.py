"""
Model benchmark — measures average wall-clock seconds per article rewrite.

Runs each model in MODELS against the full fixture and prints a summary table.
All non-model variables are held constant at production defaults.

Run inside Docker:
    docker compose exec web python experiments/rewrite_bench.py
"""
import json
import sys
import time
from pathlib import Path

import django.conf

OLLAMA_URL = 'http://host.docker.internal:11434'

# Models to benchmark — skip deepseek-r1 (reasoning) and nomic-embed-text (embeddings)
MODELS = [
    'qwen2.5:3b',
    'gemma3:4b',
    'gemma4:e4b',
    'qwen3:4b',
    'qwen3:30b-a3b',
]

# Fixed production defaults — same for every model
TEMPERATURE = 0.7
NUM_PREDICT = 1024

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DATA = Path(__file__).parent / 'data' / 'sample_articles.json'
articles = json.loads(DATA.read_text())
n = len(articles)

results = []  # list of (model, avg, p50, p90, quote_warnings)

for model in MODELS:
    if not django.conf.settings.configured:
        django.conf.settings.configure(
            OLLAMA_URL=OLLAMA_URL,
            OLLAMA_MODEL=model,
            OLLAMA_MODEL_FAST=model,
        )
    else:
        django.conf.settings.OLLAMA_MODEL = model
        django.conf.settings.OLLAMA_MODEL_FAST = model

    # Re-import to pick up fresh settings
    from rewriter import extractor, rewrite  # noqa: E402

    # Patch options without altering prompts or logic
    import httpx
    from rewriter.rewrite import (
        _split_and_mark, _stitch_quotes, _enforce_headings,
        _SYSTEM_PROMPT, _BIAS_PROMPTS, _USER_PROMPT,
    )

    def _bench_generate(content, entities, numbers, quotes, bias='neutral', _model=model):
        _ = quotes
        marked_content, spans = _split_and_mark(content)
        entities_block  = ', '.join(entities) if entities else '(ninguna)'
        numbers_inline  = ', '.join(numbers[:20]) if numbers else 'los del texto'
        bias_directive  = _BIAS_PROMPTS[bias]
        bias_line       = f"Bias: {bias_directive}\n" if bias_directive else ''
        user_msg = _USER_PROMPT.format(
            bias_line=bias_line,
            entities_block=entities_block,
            numbers_inline=numbers_inline,
            content=marked_content,
        )
        payload = {
            'model': _model,
            'messages': [
                {'role': 'system', 'content': _SYSTEM_PROMPT},
                {'role': 'user',   'content': user_msg},
            ],
            'stream': False,
            'options': {'temperature': TEMPERATURE, 'num_predict': NUM_PREDICT},
        }
        if _model.startswith('qwen3'):
            payload['think'] = False
        response = httpx.post(
            f"{OLLAMA_URL}/api/chat",
            json=payload,
            timeout=600.0,
        )
        response.raise_for_status()
        rewritten = response.json()['message']['content'].strip()
        for prefix in ('Aquí', 'Aquí está', 'El artículo', 'ARTÍCULO REESCRITO:'):
            if rewritten.startswith(prefix):
                first_newline = rewritten.find('\n')
                if first_newline != -1:
                    rewritten = rewritten[first_newline:].strip()
                break
        if not rewritten:
            raise RuntimeError("Ollama returned an empty rewrite")
        return _stitch_quotes(_enforce_headings(rewritten), spans)

    rewrite.generate = _bench_generate

    print(f"\n── {model}  (temp={TEMPERATURE}  num_predict={NUM_PREDICT}  n={n}) ──", flush=True)
    print(f"{'#':>3}  {'secs':>6}  {'running_avg':>11}  {'tokens_in':>9}", flush=True)

    durations = []
    _qw = [0]

    import logging

    class _QuoteWarnCounter(logging.Handler):
        def emit(self, record):
            if 'quote marker' in record.getMessage().lower():
                _qw[0] += 1

    handler = _QuoteWarnCounter()
    logging.getLogger('rewriter.rewrite').addHandler(handler)

    for i, art in enumerate(articles, 1):
        t0 = time.perf_counter()
        try:
            extracted = extractor.extract(art['content_original'])
            rewrite.generate(
                content=art['content_original'],
                entities=extracted['entities'],
                numbers=extracted['numbers'],
                quotes=extracted['quotes'],
                bias='neutral',
            )
        except Exception as exc:
            elapsed = time.perf_counter() - t0
            print(f"{i:>3}  FAILED ({exc})", flush=True)
            continue
        elapsed = time.perf_counter() - t0
        durations.append(elapsed)
        running_avg = sum(durations) / len(durations)
        print(
            f"{i:>3}  {elapsed:>6.1f}s  {running_avg:>10.1f}s  {len(art['content_original'].split()):>9}",
            flush=True,
        )

    logging.getLogger('rewriter.rewrite').removeHandler(handler)

    nd = len(durations)
    avg = sum(durations) / nd
    p50 = sorted(durations)[nd // 2]
    p90 = sorted(durations)[int(nd * 0.9)]
    results.append((model, avg, p50, p90, _qw[0]))

# ── Summary table ─────────────────────────────────────────────────────────────
print('\n' + '─' * 62)
print(f"{'model':<18}  {'avg':>7}  {'p50':>7}  {'p90':>7}  {'quote_warn':>10}")
print('─' * 62)
for model, avg, p50, p90, qw in sorted(results, key=lambda r: r[1]):
    print(f"{model:<18}  {avg:>6.1f}s  {p50:>6.1f}s  {p90:>6.1f}s  {qw:>10}")
print('─' * 62)
# Required output format
best_avg = min(r[1] for r in results)
print(f"\navg_seconds: {best_avg:.2f}")
