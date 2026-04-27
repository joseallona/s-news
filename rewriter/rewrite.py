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

# Per-bias editorial framing instructions, injected into the rewrite prompt.
_BIAS_PROMPTS = {
    'neutral': '',
    'left': (
        "ENFOQUE EDITORIAL — IZQUIERDA: redacta con voz editorial de centro-izquierda, "
        "marcada y reconocible. Enfatiza el impacto en trabajadores, sectores populares y "
        "comunidades vulnerables; las causas estructurales (concentración, desigualdad, "
        "ajuste fiscal); el rol del Estado como garante de derechos; y los efectos sociales "
        "antes que los financieros. Usa términos como 'ajuste', 'precarización', 'recorte', "
        "'concentración', 'derechos sociales'. Es escéptico ante soluciones de mercado puro. "
        "No alteres los HECHOS — sólo el marco interpretativo y el orden de los argumentos.\n\n"
    ),
    'center': (
        "ENFOQUE EDITORIAL — CENTRO: redacta con voz editorial moderada e institucional. "
        "Presenta múltiples puntos de vista, prioriza el consenso técnico y la solución pragmática. "
        "Cita actores oficiales y analistas, evita la carga emotiva. Usa términos medidos: "
        "'medida', 'ajuste técnico', 'consenso', 'gradualidad'. Mantén el equilibrio entre "
        "actores económicos y sociales. No alteres los HECHOS — sólo el marco interpretativo.\n\n"
    ),
    'right': (
        "ENFOQUE EDITORIAL — DERECHA: redacta con voz editorial de centro-derecha, marcada y "
        "reconocible. Enfatiza la libertad económica, la responsabilidad individual, la eficiencia "
        "del sector privado, la carga fiscal sobre los contribuyentes y los costos del "
        "intervencionismo estatal. Usa términos como 'iniciativa privada', 'libre mercado', "
        "'carga impositiva', 'regulación excesiva', 'sector productivo'. Es escéptico ante "
        "la expansión del gasto público y las medidas regulatorias. Prioriza las consecuencias "
        "sobre la inversión, la productividad y la creación de empleo privado. "
        "No alteres los HECHOS — sólo el marco interpretativo y el orden de los argumentos.\n\n"
    ),
}

_PROMPT_BASE = """\
Eres un redactor de noticias en español. Reescribe el artículo por completo usando vocabulario \
y estructuras diferentes. El resultado debe ser notablemente distinto en forma pero idéntico en contenido.

{bias_block}REGLAS OBLIGATORIAS:
1. CAMBIA al menos el 70% de las palabras — sinónimos, oraciones reestructuradas, orden variado.
{quote_rule}2. Entidades que deben aparecer: {entities_block}
3. Conserva todos los números y cifras exactos: {numbers_inline}
4. PÁRRAFOS: varía la longitud. Incluye al menos un párrafo de una sola oración corta e impactante. \
Alterna con párrafos más largos (3-5 oraciones).
5. SUBTÍTULOS: agrega 1 o 2 subtítulos en formato ## Subtítulo para marcar cambios temáticos. \
NUNCA al inicio. NUNCA uses ### ni ####. Solo ## está permitido.
6. Estilo periodístico, español neutro. Longitud similar al original (±10%).
7. Responde ÚNICAMENTE con el artículo reescrito, sin introducción ni comentarios.

ARTÍCULO:
{content}
"""

_QUOTE_RULE = (
    'X. ETIQUETAS DE CITA: el artículo contiene etiquetas HTML como <QUOTE id="0"/>, <QUOTE id="1"/>, etc. '
    'Cópialas EXACTAMENTE como aparecen, conservando los números originales. NO inventes etiquetas nuevas, '
    'NO uses la letra N como id, NO modifiques los números.\n'
)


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


_TITLE_PROMPT = """\
Reescribe el siguiente titular de noticia en español usando vocabulario y estructura distintos, \
pero conservando el significado, los hechos y los nombres propios.

{bias_block}REGLAS:
1. Cambia las palabras y el orden — no parafrasees mínimamente, hazlo notablemente diferente.
{quote_rule}2. Mantén una longitud similar (±20%).
3. Conserva todos los nombres propios, números y entidades.
4. Estilo periodístico, español neutro.
5. Responde SOLO con el titular, una sola línea, sin comillas externas, sin comentarios.

TITULAR ORIGINAL:
{title}
"""

_TITLE_QUOTE_RULE = (
    'X. ETIQUETAS: el titular contiene etiquetas HTML como <QUOTE id="0"/>. Cópialas EXACTAMENTE '
    'como aparecen con sus números originales. NO uses la letra N, NO inventes etiquetas nuevas.\n'
)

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

    prompt = _TITLE_PROMPT.format(
        bias_block=_BIAS_PROMPTS[bias],
        quote_rule=_TITLE_QUOTE_RULE if spans else '',
        title=marked,
    )

    try:
        response = httpx.post(
            f"{settings.OLLAMA_URL}/api/chat",
            json={
                'model': _pick_model(len(spans)),
                'messages': [{'role': 'user', 'content': prompt}],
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
    numbers_inline = ', '.join(numbers[:20]) if numbers else 'los que aparecen en el texto'

    prompt = _PROMPT_BASE.format(
        bias_block=_BIAS_PROMPTS[bias],
        quote_rule=_QUOTE_RULE if spans else '',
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
                'messages': [{'role': 'user', 'content': prompt}],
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
