import logging
import re

from apps.topics.models import COUNTRY_ALIASES

# Title patterns that unambiguously identify category/index pages
_INDEX_TITLE_RE = re.compile(
    r'^(noticias\s*(y|e)\s*novedades|últimas\s*noticias|noticias\s*de\s|'
    r'titulares|ranking\b|opinión$|análisis$|política$|economía\s*(y|e)|'
    r'sociedad$|tecnología$|salud$|deportes$|cultura$|internacional$|'
    r'mundo$|todos?\s*los?\s*artículos|archivo)',
    re.IGNORECASE,
)

# Domain/URL in title → nav link or section page (e.g. "Renovables & TE • econojournal.com.ar")
_DOMAIN_IN_TITLE_RE = re.compile(r'[\w.-]+\.(com|ar|mx|es|cl|co|pe|br|net|org)(\.[a-z]{2})?', re.IGNORECASE)

logger = logging.getLogger(__name__)

# Verbs that signal a topic entity is the focus of the sentence
_INFO_VERBS = frozenset({
    'anunciar', 'aprobar', 'decidir', 'firmar', 'acordar', 'rechazar',
    'presentar', 'revelar', 'confirmar', 'advertir', 'señalar', 'explicar',
    'destacar', 'informar', 'reportar', 'publicar', 'indicar', 'sostener',
    'asegurar', 'afirmar', 'declarar', 'negar', 'ordenar', 'establecer',
    'proponer', 'lanzar', 'implementar', 'autorizar', 'invertir', 'instalar',
    'construir', 'desarrollar', 'operar', 'producir', 'generar', 'exportar',
    'importar', 'vender', 'comprar', 'contratar', 'licitar', 'adjudicar',
    'inaugurar', 'habilitar', 'suspender', 'cancelar', 'posponer', 'ampliar',
    'reducir', 'aumentar', 'bajar', 'subir', 'registrar', 'alcanzar',
})

# Dependency relation base weights
_DEP_WEIGHTS = {
    'nsubj':     1.0,   # nominal subject — term is doing something
    'nsubjpass': 0.8,   # passive subject — term is acted upon
    'obj':       0.7,   # direct object
    'dobj':      0.7,
    'iobj':      0.5,   # indirect object
    'obl':       0.3,   # oblique (prepositional) — passing mention
    'nmod':      0.25,
    'appos':     0.2,
    'amod':      0.15,
}
_DEP_DEFAULT = 0.1

_nlp = None


def _get_nlp():
    global _nlp
    if _nlp is None:
        import spacy
        _nlp = spacy.load('es_core_news_lg')
        logger.info("spaCy model loaded for scoring")
    return _nlp


def _content_quality_multiplier(title: str, doc) -> float:
    """
    Returns a penalty multiplier (0–1) for index/category pages.

    Three signals in order of strength:
    1. Title matches known index patterns → 0.15×  (hard rule)
    2. Title has no verb → 0.45×              (nominal label)
    3. Content is highly repetitive → 0.25×   (listing of teasers)
    """
    # Signal 1a: explicit index title pattern — strongest signal
    if title and _INDEX_TITLE_RE.match(title.strip()):
        return 0.15

    # Signal 1b: domain/URL in title → nav link or section page
    if title and _DOMAIN_IN_TITLE_RE.search(title):
        return 0.15

    multiplier = 1.0

    # Signal 2: title has no verb
    if title:
        try:
            title_doc = _get_nlp()(title)
            has_verb = any(t.pos_ in ('VERB', 'AUX') for t in title_doc)
            if not has_verb:
                multiplier *= 0.45
        except Exception:
            pass

    # Signal 3: repeated content chunks (index pages copy-paste the same teasers)
    # Split by ". " to get finer segments than spaCy sentences
    raw_text = ' '.join(t.text for t in doc)
    chunks = [c.strip() for c in raw_text.split('. ') if len(c.strip()) > 40]
    if len(chunks) >= 4:
        unique_ratio = len(set(chunks)) / len(chunks)
        if unique_ratio < 0.75:
            multiplier *= 0.25

    return multiplier


def _term_tokens(sent, term: str):
    """Return tokens in the sentence that represent this term."""
    words = term.split()
    if len(words) == 1:
        return [t for t in sent if t.text.lower() == term or t.lemma_.lower() == term]
    # Multi-word: match the syntactic head (last noun-like word)
    head = words[-1]
    return [t for t in sent if t.text.lower() == head or t.lemma_.lower() == head]


def _syntactic_score(text: str, ontology: dict, title: str = '') -> float:
    """
    Score using spaCy dependency parsing.

    Topic terms that appear as subjects/objects of informational verbs score
    higher than terms that only appear in modifiers or prepositional phrases.
    """
    if not ontology or not text:
        return 0.0

    core_terms  = [t.lower() for t in ontology.get('core_terms', [])]
    entities    = [t.lower() for t in ontology.get('entities', [])]
    exclusions  = [t.lower() for t in ontology.get('exclusion_terms', [])]
    weights_cfg = ontology.get('relevance_weights', {})

    all_terms = [
        (t, weights_cfg.get('core_terms', 1.0))   for t in core_terms
    ] + [
        (t, weights_cfg.get('entities', 0.7))     for t in entities
    ]

    if not all_terms:
        return 0.0

    try:
        nlp = _get_nlp()
    except Exception as exc:
        logger.warning("spaCy unavailable for scoring: %s", exc)
        return 0.0, 1.0

    # Cap text length for performance
    text_cut = ' '.join(text.split()[:800])
    text_lower = text_cut.lower()

    # Exclusion multiplier
    excl_mult = 1.0
    for term in exclusions:
        if term in text_lower:
            excl_mult *= 0.5

    doc = nlp(text_cut)
    quality = _content_quality_multiplier(title, doc)
    sentence_scores = []

    for sent in doc.sents:
        sent_lower = sent.text.lower()
        sent_score = 0.0

        for term, term_weight in all_terms:
            if term not in sent_lower:
                continue

            tokens = _term_tokens(sent, term)
            if not tokens:
                # Term matched in sentence text but no exact token found
                # (e.g. inflected form) — give a small flat credit
                sent_score += term_weight * _DEP_DEFAULT
                continue

            for token in tokens:
                dep = token.dep_
                head_lemma = token.head.lemma_.lower() if token.head != token else ''
                base = _DEP_WEIGHTS.get(dep, _DEP_DEFAULT)

                # Boost when the dep relation ties the term to an informational verb
                if head_lemma in _INFO_VERBS and dep in ('nsubj', 'nsubjpass', 'obj', 'dobj'):
                    base = min(base * 1.5, 1.0)

                sent_score += term_weight * base
                break  # count each term once per sentence

        if sent_score > 0:
            sentence_scores.append(min(sent_score, 1.0))

    if not sentence_scores:
        return 0.0, quality

    # Average the top third of sentences — focus on the most relevant passages
    top_n = max(1, len(sentence_scores) // 3)
    final = sum(sorted(sentence_scores, reverse=True)[:top_n]) / top_n

    return round(min(final * excl_mult, 1.0), 4), quality


def _keyword_score(text: str, ontology: dict) -> float:
    """Original keyword-frequency scorer (kept as blend component)."""
    if not ontology or not text:
        return 0.0

    text_lower = text.lower()
    word_count = max(len(text_lower.split()), 1)
    weights = ontology.get('relevance_weights', {})
    result = 0.0

    for category, weight in (
        ('core_terms',      weights.get('core_terms', 1.0)),
        ('entities',        weights.get('entities', 0.7)),
        ('related_concepts', weights.get('related_concepts', 0.4)),
    ):
        for term in ontology.get(category, []):
            count = text_lower.count(term.lower())
            if count:
                result += weight * min(count / word_count * 50, 1.0)

    for term in ontology.get('exclusion_terms', []):
        if term.lower() in text_lower:
            result *= 0.5

    return round(min(result, 1.0), 4)


def score(text: str, ontology: dict, title: str = '') -> float:
    """
    Blend of keyword-frequency (40%) and syntactic-dependency (60%) scores,
    multiplied by a content-quality factor that penalises index/category pages.
    """
    kw = _keyword_score(text, ontology)
    sy, quality = _syntactic_score(text, ontology, title=title)

    blend = (kw * 0.4 + sy * 0.6) if sy > 0.0 else kw
    return round(min(blend * quality, 1.0), 4)


def geo_relevant(text: str, focus_country: str) -> bool:
    """Return True if the article content mentions the focus country."""
    if not focus_country or focus_country == 'INT':
        return False
    aliases = COUNTRY_ALIASES.get(focus_country.upper(), [])
    if not aliases:
        return False
    text_lower = text.lower()
    return any(alias in text_lower for alias in aliases)


def apply_country_weight(
    base_score: float,
    source_country: str,
    focus_country: str,
    is_geo_relevant: bool,
    international_pct: int,
) -> float:
    """
    Apply geographic weighting to a base relevance score.

    Logic: boost focus-country articles rather than penalising others.
    Strong ontology-relevant content scores > 0.7 regardless of geography.

    - Domestic source, geo-relevant  → boost by up to 15% (based on international_pct)
    - Domestic source, not geo       → full base score (no penalty)
    - International source           → base × max(international_pct/100, 0.8)
                                       floor at 0.8 ensures strong articles stay > 0.7
    """
    if not focus_country or focus_country == 'INT':
        return base_score

    is_domestic = source_country.upper() == focus_country.upper() if source_country else False

    if is_domestic:
        if is_geo_relevant:
            # Boost local content; stronger boost when international_pct is low
            boost = 1.0 + (1.0 - international_pct / 100) * 0.15
            return round(min(base_score * boost, 1.0), 4)
        return base_score  # domestic source, no focus-country mention — no change

    # International source: soft floor so strong on-topic content stays above 0.7
    weight = max(international_pct / 100, 0.8)
    return round(base_score * weight, 4)
