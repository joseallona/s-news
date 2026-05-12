"""
Fuse → quantize → evaluate on the bench fixture.
Skips training entirely — use when adapters/adapters.safetensors already exists.

Speed experiments active:
  - 4-bit re-quantization of fused model
  - temperature 0.1
  - batch inference (BATCH_SIZE articles processed simultaneously)

Run on Mac host:
    python experiments/finetune/eval_only.py

Requires spaCy on the host:
    pip install spacy && python -m spacy download es_core_news_lg

Prints a single final line:
    avg_seconds: <float>
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

BASE_MODEL     = 'mlx-community/Qwen2.5-3B-Instruct-4bit'
ROOT           = Path(__file__).resolve().parent.parent.parent
ADAPTER_DIR    = ROOT / 'experiments' / 'finetune' / 'adapters'
FUSED_DIR      = ROOT / 'experiments' / 'finetune' / 'fused-model'
QUANTIZED_DIR  = ROOT / 'experiments' / 'finetune' / 'fused-model-4bit'
BENCH_DATA     = ROOT / 'experiments' / 'data' / 'sample_articles.json'

TEMPERATURE = 0.3
MAX_TOKENS  = 2048

sys.path.insert(0, str(ROOT))

# ── 1. Fuse ───────────────────────────────────────────────────────────────────
cmd = [
    sys.executable, '-m', 'mlx_lm', 'fuse',
    '--model',        BASE_MODEL,
    '--adapter-path', str(ADAPTER_DIR),
    '--save-path',    str(FUSED_DIR),
    '--dequantize',
]
print(f"\n$ {' '.join(cmd)}", flush=True)
subprocess.run(cmd, check=True)

# ── 2. Re-quantize to 4-bit ───────────────────────────────────────────────────
import shutil
if QUANTIZED_DIR.exists():
    shutil.rmtree(QUANTIZED_DIR)

cmd = [
    sys.executable, '-m', 'mlx_lm', 'convert',
    '--hf-path',  str(FUSED_DIR),
    '--mlx-path', str(QUANTIZED_DIR),
    '-q',
]
print(f"\n$ {' '.join(cmd)}", flush=True)
subprocess.run(cmd, check=True)

# ── 3. Prompts and helpers ────────────────────────────────────────────────────
_SYSTEM_PROMPT = (
    "Eres redactor de noticias en español. Reescribe el artículo cambiando vocabulario y "
    "estructura, conservando todos los hechos, números, entidades y etiquetas <QUOTE id=\"N\"/> "
    "exactas. Estilo periodístico neutro, longitud similar. Subtítulos con ## sólo si son "
    "necesarios. Responde sólo con el artículo reescrito."
)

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

# ── 4. Load quantized model ───────────────────────────────────────────────────
print("\n── Loading 4-bit quantized model ──", flush=True)
from mlx_lm import load

model, tokenizer = load(str(QUANTIZED_DIR))


# ── 5. Benchmark ──────────────────────────────────────────────────────────────
from mlx_lm import generate as mlx_generate
from mlx_lm.sample_utils import make_sampler

sampler = make_sampler(temp=TEMPERATURE)

print(f"\n── Evaluating (sequential, temp={TEMPERATURE}, 4-bit) ──", flush=True)

articles = json.loads(BENCH_DATA.read_text())
n = len(articles)

print(f"{'#':>3}  {'secs':>6}  {'running_avg':>11}  {'words':>6}  title", flush=True)

durations = []
t_total   = time.perf_counter()

for i, art in enumerate(articles, 1):
    content = art['content_original']
    marked_content, _ = _split_and_mark(content)
    extracted = extract(content)
    entities_block = ', '.join(extracted['entities']) if extracted['entities'] else '(ninguna)'
    numbers_inline = ', '.join(extracted['numbers'][:20]) if extracted['numbers'] else 'los del texto'
    user_msg = _USER_PROMPT.format(
        bias_line='', entities_block=entities_block,
        numbers_inline=numbers_inline, content=marked_content,
    )
    messages = [
        {'role': 'system', 'content': _SYSTEM_PROMPT},
        {'role': 'user',   'content': user_msg},
    ]
    prompt = tokenizer.apply_chat_template(messages, add_generation_prompt=True, tokenize=False)

    t0 = time.perf_counter()
    mlx_generate(model, tokenizer, prompt=prompt, max_tokens=MAX_TOKENS, sampler=sampler, verbose=False)
    elapsed = time.perf_counter() - t0
    durations.append(elapsed)

    running_avg = sum(durations) / len(durations)
    words = len(content.split())
    print(f"{i:>3}  {elapsed:>6.1f}s  {running_avg:>10.1f}s  {words:>6}  {art['title'][:55]}", flush=True)

total_elapsed = time.perf_counter() - t_total
avg = sum(durations) / len(durations)
p50 = sorted(durations)[n // 2]
p90 = sorted(durations)[int(n * 0.9)]

print(f"\ntotal wall time : {total_elapsed:.1f}s")
print(f"p50             : {p50:.1f}s")
print(f"p90             : {p90:.1f}s")
print(f"avg_seconds: {avg:.2f}")

# ── Spot-check article #1 ─────────────────────────────────────────────────────
art = articles[0]
content = art['content_original']
marked_content, _ = _split_and_mark(content)
extracted = extract(content)
entities_block = ', '.join(extracted['entities']) if extracted['entities'] else '(ninguna)'
numbers_inline = ', '.join(extracted['numbers'][:20]) if extracted['numbers'] else 'los del texto'
user_msg = _USER_PROMPT.format(bias_line='', entities_block=entities_block, numbers_inline=numbers_inline, content=marked_content)
messages = [{'role': 'system', 'content': _SYSTEM_PROMPT}, {'role': 'user', 'content': user_msg}]
prompt = tokenizer.apply_chat_template(messages, add_generation_prompt=True, tokenize=False)
rewrite = mlx_generate(model, tokenizer, prompt=prompt, max_tokens=MAX_TOKENS, sampler=sampler, verbose=False)

print("\n── ORIGINAL ──────────────────────────────────────────────────────────────")
print(content)
print("\n── REWRITE ───────────────────────────────────────────────────────────────")
print(rewrite)
