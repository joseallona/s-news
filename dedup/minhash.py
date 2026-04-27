import logging
import re

import numpy as np
from datasketch import MinHash, MinHashLSH

logger = logging.getLogger(__name__)

NUM_PERM = 128
THRESHOLD = 0.8
_LSH_BASENAME = b'snews:lsh'


def _redis_params() -> dict:
    from urllib.parse import urlparse
    from django.conf import settings
    p = urlparse(settings.CELERY_BROKER_URL)
    return {
        'host': p.hostname or 'redis',
        'port': p.port or 6379,
        'db': int((p.path or '/0').lstrip('/') or 0),
    }


def _lsh() -> MinHashLSH:
    return MinHashLSH(
        threshold=THRESHOLD,
        num_perm=NUM_PERM,
        storage_config={
            'type': 'redis',
            'basename': _LSH_BASENAME,
            'redis': _redis_params(),
        },
    )


def compute(text: str) -> MinHash:
    m = MinHash(num_perm=NUM_PERM)
    for gram in _shingle(_clean(text)):
        m.update(gram.encode())
    return m


def to_bytes(m: MinHash) -> bytes:
    return m.hashvalues.tobytes()


def from_bytes(data: bytes) -> MinHash:
    m = MinHash(num_perm=NUM_PERM)
    m.hashvalues = np.frombuffer(data, dtype=np.uint64).copy()
    return m


def find_duplicate(text: str, key: str) -> str | None:
    """Return the key of a near-duplicate already in the index, or None."""
    m = compute(text)
    try:
        results = _lsh().query(m)
        return next((r for r in results if r != key), None)
    except Exception as exc:
        logger.warning("MinHash LSH query failed (degrading gracefully): %s", exc)
        return None


def add(text: str, key: str) -> bytes:
    """Insert into LSH index. Returns signature bytes for DB storage."""
    m = compute(text)
    try:
        lsh = _lsh()
        if key not in lsh:
            lsh.insert(key, m)
    except Exception as exc:
        logger.warning("MinHash LSH insert failed: %s", exc)
    return to_bytes(m)


def rebuild_from_db() -> int:
    """Repopulate Redis LSH index from stored signatures. Returns count inserted."""
    from apps.articles.models import Article

    lsh = _lsh()
    count = 0
    qs = Article.objects.exclude(
        status=Article.Status.DUPLICATE
    ).exclude(
        minhash_signature=None
    ).values('url_hash', 'minhash_signature')

    for row in qs.iterator(chunk_size=500):
        key = row['url_hash']
        try:
            if key not in lsh:
                m = from_bytes(bytes(row['minhash_signature']))
                lsh.insert(key, m)
                count += 1
        except Exception as exc:
            logger.warning("Skipping %s during rebuild: %s", key, exc)

    return count


# --- internals ---

def _clean(text: str) -> str:
    text = text.lower()
    text = re.sub(r'<[^>]+>', ' ', text)
    text = re.sub(r'[^\w\s]', ' ', text)
    return re.sub(r'\s+', ' ', text).strip()


def _shingle(text: str, n: int = 3) -> set:
    words = text.split()
    if len(words) < n:
        return set(words)
    return {' '.join(words[i:i + n]) for i in range(len(words) - n + 1)}
