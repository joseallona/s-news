import re
import logging

logger = logging.getLogger(__name__)

# Matches quoted spans — ASCII, guillemets, and typographic smart quotes
_OPEN_QUOTES  = '«"“‟″'
_CLOSE_QUOTES = '»"”„″'
_QUOTE_RE = re.compile(
    f'[{re.escape(_OPEN_QUOTES)}]([^{re.escape(_OPEN_QUOTES + _CLOSE_QUOTES)}\n]{{10,300}})[{re.escape(_CLOSE_QUOTES)}]'
)

_NER_LABELS = {'PER', 'ORG', 'LOC'}  # drop MISC — too noisy
_nlp = None


def _get_nlp():
    global _nlp
    if _nlp is None:
        import spacy
        _nlp = spacy.load('es_core_news_lg')
        logger.info("spaCy model loaded")
    return _nlp


def extract(text: str) -> dict:
    """
    Returns:
      entities  — named entities (people, orgs, places)
      numbers   — numeric strings (figures, percentages, years)
      quotes    — verbatim quoted strings (without delimiters)
    """
    doc = _get_nlp()(text)

    entities = list({ent.text.strip() for ent in doc.ents if ent.label_ in _NER_LABELS and len(ent.text.strip()) > 2})[:20]
    numbers = list({m.group() for m in re.finditer(r'\b\d[\d.,% ]*\b', text)})[:15]
    quotes = _QUOTE_RE.findall(text)[:5]

    return {'entities': entities, 'numbers': numbers, 'quotes': quotes}
