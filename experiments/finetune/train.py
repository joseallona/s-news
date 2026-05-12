"""
Autoresearch-editable training + evaluation script.

Trains a LoRA adapter on top of Qwen2.5-3B-Instruct using mlx-lm,
fuses the adapter, then evaluates with direct mlx inference on the
same 25-article bench fixture.

Run on the Mac host (not Docker — mlx requires Apple Silicon):
    python experiments/finetune/train.py

Requires spaCy on the host for entity extraction (must match training format):
    pip install spacy && python -m spacy download es_core_news_lg

Prints a single final line:
    avg_seconds: <float>

Lower is better. Compare against H3 baseline: 19.4s
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

# ── Hyperparams — autoresearch edits these ────────────────────────────────────
BASE_MODEL    = 'mlx-community/Qwen2.5-3B-Instruct-4bit'  # pre-quantized, faster to load
LORA_LAYERS   = 8       # 16 caused Metal OOM; 8 fits in unified memory
LEARNING_RATE = 1e-4    # H7: conservative rate, less forgetting
ITERS         = 2000    # scaled for ~400 article dataset (~1x coverage)
BATCH_SIZE    = 2       # samples per step
MAX_SEQ_LEN   = 2560    # max tokens per example (input + output)

# Paths (relative to project root)
ROOT        = Path(__file__).resolve().parent.parent.parent
DATA_DIR    = ROOT / 'experiments' / 'finetune' / 'data'
ADAPTER_DIR = ROOT / 'experiments' / 'finetune' / 'adapters'
FUSED_DIR   = ROOT / 'experiments' / 'finetune' / 'fused-model'
BENCH_DATA  = ROOT / 'experiments' / 'data' / 'sample_articles.json'

sys.path.insert(0, str(ROOT))


def run(cmd: list, **kwargs):
    print(f"\n$ {' '.join(str(c) for c in cmd)}", flush=True)
    subprocess.run(cmd, check=True, **kwargs)


# ── 1. Train ──────────────────────────────────────────────────────────────────
run([
    sys.executable, '-m', 'mlx_lm', 'lora',
    '--model',          BASE_MODEL,
    '--train',
    '--data',           str(DATA_DIR),
    '--adapter-path',   str(ADAPTER_DIR),
    '--iters',          str(ITERS),
    '--batch-size',     str(BATCH_SIZE),
    '--learning-rate',  str(LEARNING_RATE),
    '--num-layers',     str(LORA_LAYERS),
    '--max-seq-length', str(MAX_SEQ_LEN),
    '--val-batches',    '10',
    '--save-every',     '200',
])

# ── 2. Fuse adapters into model weights ───────────────────────────────────────
run([
    sys.executable, '-m', 'mlx_lm', 'fuse',
    '--model',        BASE_MODEL,
    '--adapter-path', str(ADAPTER_DIR),
    '--save-path',    str(FUSED_DIR),
    '--dequantize',
])

# ── 3. Evaluate with direct mlx inference ─────────────────────────────────────
_SYSTEM_PROMPT = (
    "Eres redactor de noticias en español. Reescribe el artículo cambiando vocabulario y "
    "estructura, conservando todos los hechos, números, entidades y etiquetas <QUOTE id=\"N\"/> "
    "exactas. Estilo periodístico neutro, longitud similar. Subtítulos con ## sólo si son "
    "necesarios. Responde sólo con el artículo reescrito."
)

# Matches training format exactly (see export_data.py)
_USER_PROMPT = "{bias_line}Entidades: {entities_block}\nNúmeros: {numbers_inline}\n\n{content}\n"

_OPEN_QUOTES  = '«""‟″'
_CLOSE_QUOTES = '»""„″'
_QUOTE_SPAN_RE = re.compile(
    f'([{re.escape(_OPEN_QUOTES)}])([^{re.escape(_OPEN_QUOTES + _CLOSE_QUOTES)}\n]{{10,300}})([{re.escape(_CLOSE_QUOTES)}])'
)

def _split_and_mark(content):
    spans = []
    def _replace(m):
        spans.append(m.group(0))
        return f'<QUOTE id="{len(spans)-1}"/>'
    return _QUOTE_SPAN_RE.sub(_replace, content), spans

try:
    from rewriter.extractor import extract
except ImportError as e:
    print(f"ERROR: could not import extractor — {e}")
    print("Run: pip install spacy && python -m spacy download es_core_news_lg")
    sys.exit(1)

print("\n── Evaluating fused model ──", flush=True)

from mlx_lm import load, generate  # noqa: E402 — import after training completes
from mlx_lm.sample_utils import make_sampler

model, tokenizer = load(str(FUSED_DIR))
sampler = make_sampler(temp=0.3)

articles = json.loads(BENCH_DATA.read_text())
n = len(articles)
durations = []

print(f"{'#':>3}  {'secs':>6}  {'running_avg':>11}  {'words':>6}  title", flush=True)

for i, art in enumerate(articles, 1):
    content = art['content_original']
    marked_content, spans = _split_and_mark(content)
    extracted = extract(content)

    entities_block = ', '.join(extracted['entities']) if extracted['entities'] else '(ninguna)'
    numbers_inline = ', '.join(extracted['numbers'][:20]) if extracted['numbers'] else 'los del texto'
    user_msg = _USER_PROMPT.format(
        bias_line='',
        entities_block=entities_block,
        numbers_inline=numbers_inline,
        content=marked_content,
    )

    messages = [
        {'role': 'system', 'content': _SYSTEM_PROMPT},
        {'role': 'user',   'content': user_msg},
    ]
    prompt = tokenizer.apply_chat_template(
        messages, add_generation_prompt=True, tokenize=False
    )

    t0 = time.perf_counter()
    generate(model, tokenizer, prompt=prompt, max_tokens=2048, sampler=sampler, verbose=False)
    elapsed = time.perf_counter() - t0
    durations.append(elapsed)

    running_avg = sum(durations) / len(durations)
    words = len(content.split())
    print(f"{i:>3}  {elapsed:>6.1f}s  {running_avg:>10.1f}s  {words:>6}  {art['title'][:55]}", flush=True)

avg = sum(durations) / len(durations)
p50 = sorted(durations)[n // 2]
p90 = sorted(durations)[int(n * 0.9)]

print(f"\ntotal: {sum(durations):.1f}s  p50: {p50:.1f}s  p90: {p90:.1f}s")
print(f"avg_seconds: {avg:.2f}")

# ── Spot-check article #1 ─────────────────────────────────────────────────────
art = articles[0]
content = art['content_original']
marked_content, spans = _split_and_mark(content)
extracted = extract(content)
entities_block = ', '.join(extracted['entities']) if extracted['entities'] else '(ninguna)'
numbers_inline = ', '.join(extracted['numbers'][:20]) if extracted['numbers'] else 'los del texto'
user_msg = _USER_PROMPT.format(
    bias_line='',
    entities_block=entities_block,
    numbers_inline=numbers_inline,
    content=marked_content,
)
messages = [
    {'role': 'system', 'content': _SYSTEM_PROMPT},
    {'role': 'user',   'content': user_msg},
]
prompt = tokenizer.apply_chat_template(messages, add_generation_prompt=True, tokenize=False)
rewrite = generate(model, tokenizer, prompt=prompt, max_tokens=2048, sampler=sampler, verbose=False)

print("\n── ORIGINAL ──────────────────────────────────────────────────────────────")
print(content)
print("\n── REWRITE ───────────────────────────────────────────────────────────────")
print(rewrite)
