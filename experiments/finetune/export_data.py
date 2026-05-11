"""
Frozen data export — run once (or when DB grows) to build the training set.

Usage (inside Docker):
    docker compose exec web python experiments/finetune/export_data.py

Writes:
    experiments/finetune/data/train.jsonl   (~80%)
    experiments/finetune/data/valid.jsonl   (~20%)

Each line is a chat-format example that matches exactly what the model
sees in production:
    system  → _SYSTEM_PROMPT
    user    → entity/number block + marked content (QUOTE markers)
    assistant → approved neutral rewrite (quotes stitched back)
"""
import json
import os
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.local')

import django
django.setup()

from apps.articles.models import Article
from rewriter.rewrite import _SYSTEM_PROMPT, _BIAS_PROMPTS, _USER_PROMPT, _split_and_mark
from rewriter.extractor import extract

MIN_WORDS       = 100   # skip very short articles
MAX_WORDS       = 2000  # skip unusually long ones (context window pressure)
MAX_SEQ_TOKENS  = 2560  # must match train.py MAX_SEQ_LEN — examples over this are noisy
MIN_REWRITE_SCORE = 0.65  # H2: only train on high-quality rewrites
VALID_SPLIT     = 0.15
RANDOM_SEED     = 42

# H3: scraped noise lines to strip from originals and rewrites
_NOISE_PATTERNS = re.compile(
    r'^\s*(PUBLICIDAD|Ver m[aá]s:.*|VER M[AÁ]S:.*|Lea m[aá]s.*|Anuncios|Palabras clave.*|'
    r'Primera modificaci[oó]n:.*|Tiempo de lectura.*|Viene del show.*|Por:)\s*$',
    re.MULTILINE | re.IGNORECASE,
)

def _approx_tokens(text: str) -> int:
    # ~1 token per 4 chars for Spanish/English mixed text — good enough for filtering
    return len(text) // 4

from django.db.models import Q

qs = (
    Article.objects
    .filter(rewrite_status='approved')
    .filter(Q(rewrite_score__gte=MIN_REWRITE_SCORE) | Q(rewrite_score__isnull=True))
    .exclude(content_original='')
    .exclude(content_rewritten_neutral='')
    .values('content_original', 'content_rewritten_neutral')
)

examples = []
skipped = 0

for row in qs:
    original  = _NOISE_PATTERNS.sub('', row['content_original']).strip()
    rewritten = _NOISE_PATTERNS.sub('', row['content_rewritten_neutral']).strip()

    word_count = len(original.split())
    if not (MIN_WORDS <= word_count <= MAX_WORDS):
        skipped += 1
        continue

    if not rewritten:
        skipped += 1
        continue

    try:
        extracted = extract(original)
        marked_content, _ = _split_and_mark(original)

        entities_block = ', '.join(extracted['entities']) if extracted['entities'] else '(ninguna)'
        numbers_inline = ', '.join(extracted['numbers'][:20]) if extracted['numbers'] else 'los del texto'

        user_msg = _USER_PROMPT.format(
            bias_line='',
            entities_block=entities_block,
            numbers_inline=numbers_inline,
            content=marked_content,
        )
    except Exception as e:
        skipped += 1
        continue

    total_tokens = _approx_tokens(_SYSTEM_PROMPT + user_msg + rewritten)
    if total_tokens > MAX_SEQ_TOKENS:
        skipped += 1
        continue

    examples.append({
        'messages': [
            {'role': 'system',    'content': _SYSTEM_PROMPT},
            {'role': 'user',      'content': user_msg},
            {'role': 'assistant', 'content': rewritten},
        ]
    })

random.seed(RANDOM_SEED)
random.shuffle(examples)

n_valid = max(1, int(len(examples) * VALID_SPLIT))
valid   = examples[:n_valid]
train   = examples[n_valid:]

out = Path(__file__).parent / 'data'
(out / 'train.jsonl').write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in train))
(out / 'valid.jsonl').write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in valid))

print(f"train: {len(train)}  valid: {len(valid)}  skipped: {skipped}")
