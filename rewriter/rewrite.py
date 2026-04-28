import logging
import re

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)

# Matches any quoted span — handles ASCII, guillemets, and typographic smart quotes.
_OPEN_QUOTES  = '«"“‟″'  # «, ", “, ‟, ″
_CLOSE_QUOTES = '»"”„″'  # », ", ”, „, ″
_QUOTE_SPAN_RE = re.compile(
    f'([{re.escape(_OPEN_QUOTES)}])([^{re.escape(_OPEN_QUOTES + _CLOSE_QUOTES)}\n]{{10,300}})([{re.escape(_CLOSE_QUOTES)}])'
)

_MARKER_TEMPLATE = '<QUOTE id="{i}"/>'
_MARKER_RE = re.compile(r'<QUOTE id="(\d+)"\s*/>')

VALID_BIASES = ('neutral', 'left', 'center', 'right')

# Stable system prompt — same on every call, can be cached by the runtime.
# Behaviour previously enforced via verbose rules is now either: (a) implicit in
# task framing, (b) handled by post-processing (_enforce_headings, _stitch_quotes),
# or (c) verified after generation (similarity, entity, quote checks).
_SYSTEM_PROMPT = (
    "Eres redactor de noticias en español. Reescribe el artículo cambiando vocabulario y "
    "estructura, conservando todos los hechos, números, entidades y etiquetas <QUOTE id=\"N\"/> "
    "exactas. Estilo periodístico neutro, longitud similar. Subtítulos con ## sólo si son "
    "necesarios. Responde sólo con el artículo reescrito."
)

# Per-bias directive — short and crisp, used per call.
_BIAS_PROMPTS = {
    'neutral': '',
    'left':   "Voz editorial de centro-izquierda: enfatiza impacto social, desigualdad, rol del Estado. Vocabulario: ajuste, precarización, derechos sociales.",
    'center': "Voz editorial moderada institucional: múltiples puntos de vista, consenso técnico, gradualidad.",
    'right':  "Voz editorial de centro-derecha: libertad económica, eficiencia privada, carga fiscal, regulación excesiva.",
}

_USER_PROMPT = """\
{bias_line}Entidades: {entities_block}
Números: {numbers_inline}

{content}
"""


def _split_and_mark(content: str) -> tuple[str, list[str]]:
    """
    Find every quoted span in the content, replace each with <QUOTE id="N"/>,
    and return (marked_content, list_of_original_quote_spans_with_delimiters).

    The quote text never enters the LLM — only the markers do.
    """
    spans: list[str] = []

    def _replace(match: re.Match) -> str:
        idx = len(spans)
        spans.append(match.group(0))  # full span including delimiters
        return _MARKER_TEMPLATE.format(i=idx)

    marked = _QUOTE_SPAN_RE.sub(_replace, content)
    return marked, spans


_LITERAL_N_RE = re.compile(r'<QUOTE\s+id\s*=\s*"[A-Za-z]+"\s*/>')


def _stitch_quotes(rewritten: str, spans: list[str]) -> str:
    """
    Replace every <QUOTE id="N"/> marker in the rewrite with the exact original quote
    (including its original delimiters). Logs warnings for missing or extra markers.
    """
    # Defensive: remove markers with a non-numeric id (model echoed the literal placeholder text)
    if _LITERAL_N_RE.search(rewritten):
        logger.warning("Rewriter: removed literal-id quote markers (model echoed placeholder)")
        rewritten = _LITERAL_N_RE.sub('', rewritten)

    found_ids = {int(m.group(1)) for m in _MARKER_RE.finditer(rewritten)}
    expected_ids = set(range(len(spans)))

    missing = expected_ids - found_ids
    if missing:
        logger.warning(
            "Rewriter: %d quote marker(s) missing from output: %s",
            len(missing), sorted(missing),
        )

    extra = found_ids - expected_ids
    if extra:
        logger.warning("Rewriter: %d unexpected marker id(s) in output: %s", len(extra), sorted(extra))

    def _replace(match: re.Match) -> str:
        idx = int(match.group(1))
        if 0 <= idx < len(spans):
            return spans[idx]
        return match.group(0)  # unknown id, leave as-is

    return _MARKER_RE.sub(_replace, rewritten)


def _enforce_headings(text: str) -> str:
    """
    - Remove ### and #### headings (too deep)
    - Keep only ## headings, max 2, never before first content paragraph
    """
    lines = text.split('\n')
    result = []
    heading_count = 0
    content_started = False

    for line in lines:
        stripped = line.strip()

        if re.match(r'^#{3,}\s', stripped):
            continue

        if re.match(r'^##\s', stripped):
            if not content_started or heading_count >= 2:
                continue
            heading_count += 1
            result.append(line)
            continue

        if stripped:
            content_started = True
        result.append(line)

    return '\n'.join(result)


# Strips outlet/domain suffixes appended to scraped titles
_DOMAIN_SUFFIX_RE = re.compile(
    r'\s*[-|•·—–]+\s*[\w .&-]*\.[a-z]{2,}(\.[a-z]{2})?\s*$',
    re.IGNORECASE,
)


def _strip_source_suffix(title: str, source_name: str = '') -> str:
    """Remove media outlet name or domain suffix from the end of a scraped title."""
    title = title.strip()
    if source_name:
        pattern = r'\s*[-|•·—–]+\s*' + re.escape(source_name) + r'.*$'
        title = re.sub(pattern, '', title, flags=re.IGNORECASE).strip()
    title = _DOMAIN_SUFFIX_RE.sub('', title).strip()
    return title


_TITLE_SYSTEM_PROMPT = (
    "Reescribe titulares de noticias en español: cambia palabras y orden conservando hechos, "
    "nombres y etiquetas <QUOTE id=\"N\"/> exactos. Responde sólo con el titular, una línea."
)

_TITLE_USER_PROMPT = "{bias_line}{title}"

# Quote-marker count threshold for picking the fast vs default model
_FAST_QUOTE_THRESHOLD = 5


def _pick_model(quote_count: int) -> str:
    """Use the fast model when quote preservation pressure is low."""
    if quote_count <= _FAST_QUOTE_THRESHOLD:
        return settings.OLLAMA_MODEL_FAST
    return settings.OLLAMA_MODEL


def generate_title(title: str, source_name: str = '', bias: str = 'neutral') -> str:
    """Rewrite a news headline preserving any quoted spans verbatim via split-and-stitch.
    Strips outlet/domain suffixes (e.g. ' - BBC News Mundo', ' • econojournal.com.ar') first."""
    if bias not in VALID_BIASES:
        raise ValueError(f"Invalid bias {bias!r}. Must be one of {VALID_BIASES}")

    title = _strip_source_suffix(title, source_name)
    marked, spans = _split_and_mark(title)

    bias_directive = _BIAS_PROMPTS[bias]
    bias_line = f"[{bias_directive}] " if bias_directive else ''
    user_msg = _TITLE_USER_PROMPT.format(bias_line=bias_line, title=marked)

    try:
        response = httpx.post(
            f"{settings.OLLAMA_URL}/api/chat",
            json={
                'model': _pick_model(len(spans)),
                'messages': [
                    {'role': 'system', 'content': _TITLE_SYSTEM_PROMPT},
                    {'role': 'user',   'content': user_msg},
                ],
                'stream': False,
                'options': {'temperature': 0.7, 'num_predict': 120},
            },
            timeout=120.0,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Ollama title request failed: {exc}") from exc

    new_title = response.json()['message']['content'].strip()

    # Strip wrapping quotes the model might add despite instructions
    for q in ('"', '"', '"', '«»'):
        if len(q) == 1 and new_title.startswith(q) and new_title.endswith(q):
            new_title = new_title[1:-1].strip()
        elif len(q) == 2 and new_title.startswith(q[0]) and new_title.endswith(q[1]):
            new_title = new_title[1:-1].strip()

    # Take only the first line if the model spilled into multiple
    new_title = new_title.split('\n')[0].strip()

    if not new_title:
        raise RuntimeError("Ollama returned an empty title")

    return _stitch_quotes(new_title, spans)


def generate(content: str, entities: list, numbers: list, quotes: list, bias: str = 'neutral') -> str:
    # quotes arg from extractor is kept for compatibility but not used here —
    # we split/stitch directly against the raw content so delimiters are preserved.
    _ = quotes

    if bias not in VALID_BIASES:
        raise ValueError(f"Invalid bias {bias!r}. Must be one of {VALID_BIASES}")

    marked_content, spans = _split_and_mark(content)

    entities_block = ', '.join(entities) if entities else '(ninguna)'
    numbers_inline = ', '.join(numbers[:20]) if numbers else 'los del texto'

    bias_directive = _BIAS_PROMPTS[bias]
    bias_line = f"Bias: {bias_directive}\n" if bias_directive else ''
    user_msg = _USER_PROMPT.format(
        bias_line=bias_line,
        entities_block=entities_block,
        numbers_inline=numbers_inline,
        content=marked_content,
    )

    chosen_model = _pick_model(len(spans))
    logger.info("Rewriter: %d quote markers → using %s", len(spans), chosen_model)
    try:
        response = httpx.post(
            f"{settings.OLLAMA_URL}/api/chat",
            json={
                'model': chosen_model,
                'messages': [
                    {'role': 'system', 'content': _SYSTEM_PROMPT},
                    {'role': 'user',   'content': user_msg},
                ],
                'stream': False,
                'options': {'temperature': 0.7, 'num_predict': 1024},
            },
            timeout=600.0,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Ollama request failed: {exc}") from exc

    rewritten = response.json()['message']['content'].strip()

    # Strip common preamble
    for prefix in ('Aquí', 'Aquí está', 'El artículo', 'ARTÍCULO REESCRITO:'):
        if rewritten.startswith(prefix):
            first_newline = rewritten.find('\n')
            if first_newline != -1:
                rewritten = rewritten[first_newline:].strip()
            break

    if not rewritten:
        raise RuntimeError("Ollama returned an empty rewrite")

    rewritten = _stitch_quotes(rewritten, spans)
    rewritten = _enforce_headings(rewritten)
    return rewritten
