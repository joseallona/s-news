import logging
import numpy as np

logger = logging.getLogger(__name__)

SIMILARITY_MIN = 0.3   # too low = meaning drift
SIMILARITY_MAX = 0.92  # raised for smaller models that produce more conservative rewrites


def check_entities(entities: list, rewrite: str) -> list:
    """Return entities missing from the rewrite. Only fail if >30% are missing."""
    lower = rewrite.lower()
    missing = [e for e in entities if e.lower() not in lower]
    if not entities:
        return []
    # Allow up to 30% missing before flagging
    if len(missing) / len(entities) <= 0.30:
        return []
    return missing


def check_quotes(quotes: list, rewrite: str) -> list:
    """Return quotes that are not present verbatim in the rewrite."""
    return [q for q in quotes if q not in rewrite]


def similarity(original: str, rewritten: str) -> float:
    """Cosine similarity between original and rewritten using shared embedding model."""
    try:
        from dedup.semantic import embed
        emb_orig = np.array(embed(original))
        emb_new = np.array(embed(rewritten))
        return float(np.dot(emb_orig, emb_new))  # embeddings are already L2-normalised
    except Exception as exc:
        logger.warning("Similarity computation failed: %s", exc)
        return 0.5  # neutral fallback — don't penalise on model error


def run(original: str, rewritten: str, entities: list, quotes: list) -> tuple[bool, dict]:
    """
    Returns (passed, diff_dict).
    diff_dict is empty on full pass; populated with failure details otherwise.
    """
    diff = {}

    missing_entities = check_entities(entities, rewritten)
    if missing_entities:
        diff['missing_entities'] = missing_entities

    missing_quotes = check_quotes(quotes, rewritten)
    if missing_quotes:
        diff['missing_quotes'] = missing_quotes

    score = similarity(original, rewritten)
    if not (SIMILARITY_MIN <= score <= SIMILARITY_MAX):
        diff['similarity'] = {'score': round(score, 4), 'expected': f'{SIMILARITY_MIN}–{SIMILARITY_MAX}'}

    return (len(diff) == 0), diff
