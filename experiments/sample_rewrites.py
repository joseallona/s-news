"""
Generates rewrites for N articles using the current best config and saves them
to experiments/data/sample_rewrites.json for quality inspection.

Run inside Docker:
    docker compose exec web python experiments/sample_rewrites.py
"""
import json
import sys
import time
from pathlib import Path

import django.conf

OLLAMA_URL        = 'http://host.docker.internal:11434'
OLLAMA_MODEL      = 'qwen2.5:3b'
OLLAMA_MODEL_FAST = 'qwen2.5:3b'
NUM_PREDICT       = 512
N                 = 5  # number of articles to sample

if not django.conf.settings.configured:
    django.conf.settings.configure(
        OLLAMA_URL=OLLAMA_URL,
        OLLAMA_MODEL=OLLAMA_MODEL,
        OLLAMA_MODEL_FAST=OLLAMA_MODEL_FAST,
    )

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rewriter import extractor, rewrite
import httpx
from rewriter.rewrite import (
    _split_and_mark, _stitch_quotes, _enforce_headings,
    _SYSTEM_PROMPT, _BIAS_PROMPTS, _USER_PROMPT, _pick_model,
)

def generate(content, ext):
    marked_content, spans = _split_and_mark(content)
    entities_block = ', '.join(ext['entities']) if ext['entities'] else '(ninguna)'
    numbers_inline = ', '.join(ext['numbers'][:20]) if ext['numbers'] else 'los del texto'
    user_msg = _USER_PROMPT.format(
        bias_line='',
        entities_block=entities_block,
        numbers_inline=numbers_inline,
        content=marked_content,
    )
    response = httpx.post(
        f"{OLLAMA_URL}/api/chat",
        json={
            'model': OLLAMA_MODEL,
            'messages': [
                {'role': 'system', 'content': _SYSTEM_PROMPT},
                {'role': 'user',   'content': user_msg},
            ],
            'stream': False,
            'options': {'temperature': 0.7, 'num_predict': NUM_PREDICT},
        },
        timeout=600.0,
    )
    response.raise_for_status()
    rewritten = response.json()['message']['content'].strip()
    rewritten = _stitch_quotes(rewritten, spans)
    rewritten = _enforce_headings(rewritten)
    return rewritten

DATA = Path(__file__).parent / 'data' / 'sample_articles.json'
articles = json.loads(DATA.read_text())[:N]

results = []
for i, art in enumerate(articles, 1):
    content = art['content_original']
    ext = extractor.extract(content)
    t0 = time.perf_counter()
    rewritten = generate(content, ext)
    elapsed = time.perf_counter() - t0
    print(f"{i}/{N}  {elapsed:.1f}s  {art['title'][:60]}", flush=True)
    results.append({
        'id':       art['id'],
        'url':      art.get('url', ''),
        'title':    art['title'],
        'original': content,
        'rewrite':  rewritten,
        'seconds':  round(elapsed, 1),
    })

out = Path(__file__).parent / 'data' / 'sample_rewrites.json'
out.write_text(json.dumps(results, ensure_ascii=False, indent=2))
print(f"\nSaved to {out}")
