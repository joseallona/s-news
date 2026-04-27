import json
import logging

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)

_PROMPT = """\
Eres un experto en medios de comunicación en español.
Dado el siguiente tema y su ontología, sugiere entre 5 y 10 sitios web de noticias \
en español que cubran este tema de forma regular y confiable.

Tema: {description}
Términos clave: {core_terms}
Entidades relevantes: {entities}

Responde SOLO con JSON válido, sin texto adicional:
[
  {{
    "name": "Nombre del medio",
    "url": "https://url-de-la-seccion-de-noticias.com/seccion",
    "reason": "Por qué cubre este tema"
  }}
]

Instrucciones:
- Usa la URL de la sección más relevante del sitio (no la portada general si hay una sección específica)
- Incluye medios de distintos países hispanohablantes cuando aplique
- Solo medios que publiquen noticias en español
- Prioriza medios conocidos y de calidad
"""


def find(description: str, ontology: dict) -> list[dict]:
    """Ask the LLM to suggest news sources for a topic. Returns list of {name, url, reason}."""
    core_terms = ', '.join(ontology.get('core_terms', [])[:10])
    entities = ', '.join(ontology.get('entities', [])[:8])

    prompt = _PROMPT.format(
        description=description,
        core_terms=core_terms or '(ninguno)',
        entities=entities or '(ninguno)',
    )

    try:
        response = httpx.post(
            f"{settings.OLLAMA_URL}/api/chat",
            json={
                'model': settings.OLLAMA_MODEL,
                'messages': [{'role': 'user', 'content': prompt}],
                'format': 'json',
                'stream': False,
            },
            timeout=600.0,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Ollama request failed: {exc}") from exc

    raw = response.json()['message']['content']

    try:
        sources = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Ollama returned invalid JSON: {raw[:200]}") from exc

    # Model sometimes wraps the list in an object — unwrap it
    if isinstance(sources, dict):
        for v in sources.values():
            if isinstance(v, list):
                sources = v
                break
        else:
            raise RuntimeError(f"Could not extract a list from response: {list(sources.keys())}")

    if not isinstance(sources, list):
        raise RuntimeError(f"Expected a list, got: {type(sources)}")

    return [
        s for s in sources
        if isinstance(s, dict) and s.get('name') and s.get('url')
    ]
