import json
import logging

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)

_PROMPT = """Genera una ontología de noticias en español para: "{description}"

Responde SOLO con JSON válido:
{{
  "core_terms": ["término1", "término2", "término3", "término4", "término5", "término6", "término7", "término8"],
  "entities": ["entidad1", "entidad2", "entidad3", "entidad4", "entidad5", "entidad6"],
  "related_concepts": ["concepto1", "concepto2", "concepto3", "concepto4", "concepto5", "concepto6"],
  "exclusion_terms": ["excluir1", "excluir2", "excluir3", "excluir4", "excluir5", "excluir6", "excluir7", "excluir8", "excluir9", "excluir10", "excluir11", "excluir12", "excluir13", "excluir14", "excluir15", "excluir16", "excluir17", "excluir18", "excluir19", "excluir20"],
  "relevance_weights": {{"core_terms": 1.0, "entities": 0.7, "related_concepts": 0.4}}
}}

Reglas:
- core_terms: máximo 8 palabras clave centrales del tema
- entities: máximo 6 nombres propios, organizaciones o personas relevantes
- related_concepts: máximo 6 conceptos secundarios relacionados con el tema
- exclusion_terms: exactamente 20 términos de temas completamente ajenos al tópico — palabras que, si aparecen en un artículo, indican claramente que ese artículo NO pertenece a esta sección (p.ej. para Deportes: "bolsa", "dividendo", "elecciones", "sentencia")
- Solo términos en español, en minúsculas"""


def generate(description: str) -> dict:
    """Generate ontology via LLM with spaCy fallback on timeout."""
    try:
        return _llm_generate(description)
    except RuntimeError as exc:
        if "timed out" in str(exc).lower() or "timeout" in str(exc).lower():
            logger.warning("LLM timed out — using spaCy fallback for ontology")
            return _spacy_fallback(description)
        raise


def _llm_generate(description: str) -> dict:
    prompt = _PROMPT.format(description=description)
    try:
        response = httpx.post(
            f"{settings.OLLAMA_URL}/api/chat",
            json={
                "model": settings.OLLAMA_MODEL,
                "messages": [{"role": "user", "content": prompt}],
                "format": "json",
                "stream": False,
                "options": {"num_predict": 500},
            },
            timeout=600.0,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Ollama request failed: {exc}") from exc

    raw = response.json()["message"]["content"]
    try:
        ontology = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Ollama returned invalid JSON: {raw[:200]}") from exc

    _validate(ontology)
    return ontology


def _spacy_fallback(description: str) -> dict:
    """Build a basic ontology from the description using spaCy NER + tokenization."""
    try:
        import spacy
        nlp = spacy.load("es_core_news_lg")
        doc = nlp(description)
        entities = list({ent.text for ent in doc.ents if len(ent.text) > 2})[:6]
        core_terms = list({
            token.lemma_.lower() for token in doc
            if token.pos_ in ("NOUN", "PROPN") and len(token.text) > 3 and not token.is_stop
        })[:8]
        if not core_terms:
            core_terms = [w for w in description.lower().split() if len(w) > 4][:6]
    except Exception as exc:
        logger.warning("spaCy fallback failed (%s) — using raw words", exc)
        core_terms = [w for w in description.lower().split() if len(w) > 4][:6]
        entities = []

    ontology = {
        "core_terms": core_terms,
        "entities": entities,
        "related_concepts": [],
        "exclusion_terms": [],
        "relevance_weights": {"core_terms": 1.0, "entities": 0.7, "related_concepts": 0.4},
    }
    logger.info("spaCy fallback ontology generated: %d terms", len(core_terms))
    return ontology


def _validate(ontology: dict) -> None:
    required = {"core_terms", "entities", "related_concepts", "exclusion_terms", "relevance_weights"}
    missing = required - ontology.keys()
    if missing:
        raise RuntimeError(f"Ontology missing required keys: {missing}")
    for key in ("core_terms", "entities", "related_concepts", "exclusion_terms"):
        if not isinstance(ontology[key], list):
            raise RuntimeError(f"Ontology field '{key}' must be a list")
    if not ontology.get("core_terms"):
        raise RuntimeError("Ontology 'core_terms' must not be empty")
