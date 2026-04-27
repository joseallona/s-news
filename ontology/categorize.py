"""Category taxonomy generation and per-article classification.

Two phases:
1. generate_taxonomy(topic_id) — sample articles, ask LLM for 6-10 audience-friendly buckets
2. classify_article(article_id) — assign one bucket name to an article
"""
import json
import logging
import re

import httpx
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

_TAXONOMY_PROMPT = """\
Eres un editor de noticias. A continuación tienes una muestra de artículos sobre el tema "{topic_name}".
Tu tarea: agruparlos en {min_n}-{max_n} categorías que un lector general reconocería de inmediato.

REGLAS:
- Usa nombres cortos en español, sin jerga técnica (ej: "Renovables", "Tarifas y Servicios").
- Las categorías deben cubrir el grueso del corpus, ser mutuamente excluyentes y comprensibles para alguien sin formación en el tema.
- Incluye SIEMPRE una última categoría llamada "Otros" para artículos que no encajan claramente.
- Cada categoría tiene una descripción breve (una oración) que aclara qué entra ahí.

ARTÍCULOS DE MUESTRA:
{sample_block}

Responde SOLO con JSON válido:
{{
  "categories": [
    {{"name": "Nombre Categoría", "description": "qué tipo de noticias agrupa"}},
    ...
  ]
}}
"""

_CLASSIFY_PROMPT = """\
Clasifica este artículo en UNA de las siguientes categorías. Responde SOLO con el nombre exacto, sin comillas ni explicación.

CATEGORÍAS:
{categories_block}

ARTÍCULO:
Título: {title}
Resumen: {summary}
"""


def _llm_chat(prompt: str, temperature: float = 0.3, max_tokens: int = 800,
              format_json: bool = False, model: str | None = None) -> str:
    """Single-shot Ollama chat call. Returns the raw assistant message text."""
    body = {
        'model': model or settings.OLLAMA_MODEL,
        'messages': [{'role': 'user', 'content': prompt}],
        'stream': False,
        'options': {'temperature': temperature, 'num_predict': max_tokens},
    }
    if format_json:
        body['format'] = 'json'
    r = httpx.post(f"{settings.OLLAMA_URL}/api/chat", json=body, timeout=300.0)
    r.raise_for_status()
    return r.json()['message']['content'].strip()


def _sample_articles(topic, sample_size: int = 80) -> list:
    """Mix of high-relevance and recent articles."""
    from apps.articles.models import Article

    base = Article.objects.filter(
        topic=topic,
        status=Article.Status.PUBLISHED,
    ).exclude(content_original='')

    high_rel = list(base.order_by('-relevance_score')[: sample_size // 2])
    recent   = list(base.order_by('-scraped_at')[: sample_size // 2])

    seen, sample = set(), []
    for a in high_rel + recent:
        if a.pk in seen:
            continue
        seen.add(a.pk)
        sample.append(a)
    return sample[:sample_size]


def generate_taxonomy(topic_id: int, min_n: int = 6, max_n: int = 10) -> list:
    """Generate the category taxonomy for a topic from a sample of its articles.

    Stores result on topic.categories and updates taxonomy_refreshed_at.
    Returns the list of categories.
    """
    from apps.topics.models import Topic

    topic = Topic.objects.get(pk=topic_id)
    sample = _sample_articles(topic, sample_size=80)
    if len(sample) < 10:
        raise RuntimeError(f"Topic '{topic.name}' has only {len(sample)} articles — need at least 10")

    sample_block = '\n'.join(
        f'- {a.title}' + (f': {(a.summary or "")[:140]}' if a.summary else '')
        for a in sample
    )

    prompt = _TAXONOMY_PROMPT.format(
        topic_name=topic.name,
        min_n=min_n, max_n=max_n,
        sample_block=sample_block,
    )

    raw = _llm_chat(prompt, format_json=True, max_tokens=1200)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Taxonomy LLM returned invalid JSON: {raw[:300]}") from exc

    cats = data.get('categories') or []
    if not cats or not isinstance(cats, list):
        raise RuntimeError(f"Taxonomy LLM returned no categories: {raw[:300]}")

    cleaned = []
    seen_names = set()
    for c in cats:
        name = (c.get('name') or '').strip()
        desc = (c.get('description') or '').strip()
        if not name or name.lower() in seen_names:
            continue
        seen_names.add(name.lower())
        cleaned.append({'name': name, 'description': desc, 'count': 0})

    # Ensure "Otros" bucket exists
    if not any(c['name'].lower() == 'otros' for c in cleaned):
        cleaned.append({'name': 'Otros', 'description': 'Artículos que no encajan en otra categoría.', 'count': 0})

    Topic.objects.filter(pk=topic_id).update(
        categories=cleaned,
        taxonomy_refreshed_at=timezone.now(),
    )
    logger.info("Generated %d categories for topic '%s'", len(cleaned), topic.name)
    return cleaned


def classify_article(article_id: int) -> str:
    """Assign one category from the topic's taxonomy to an article."""
    from apps.articles.models import Article

    article = Article.objects.select_related('topic').get(pk=article_id)
    categories = article.topic.categories or []
    if not categories:
        return ''

    valid_names = {c['name'] for c in categories}
    categories_block = '\n'.join(f"- {c['name']}: {c['description']}" for c in categories)

    summary = (article.summary or article.content_original[:300]).strip()
    prompt = _CLASSIFY_PROMPT.format(
        categories_block=categories_block,
        title=article.title,
        summary=summary,
    )

    raw = _llm_chat(prompt, temperature=0.1, max_tokens=40)
    pick = re.sub(r'[\n"\'`*]', ' ', raw).strip()

    # Match the pick to a valid category (case-insensitive substring fallback)
    chosen = next((n for n in valid_names if n.lower() == pick.lower()), None)
    if not chosen:
        chosen = next(
            (n for n in valid_names if pick.lower() in n.lower() or n.lower() in pick.lower()),
            'Otros' if 'Otros' in valid_names else next(iter(valid_names)),
        )

    Article.objects.filter(pk=article_id).update(category=chosen)
    return chosen
