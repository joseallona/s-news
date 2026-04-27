import hashlib
from urllib.parse import urlparse, urlencode, urlunparse, parse_qs

# Common tracking params that differ across sources but point to the same article
_TRACKING_PARAMS = {
    'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content',
    'fbclid', 'gclid', 'ref', 'source', 'mc_cid', 'mc_eid', 'cmpid',
}


def normalize(url: str) -> str:
    try:
        p = urlparse(url.strip())
        params = {
            k: v for k, v in parse_qs(p.query).items()
            if k.lower() not in _TRACKING_PARAMS
        }
        query = urlencode(sorted(params.items()), doseq=True)
        return urlunparse((p.scheme.lower(), p.netloc.lower(), p.path.rstrip('/'), '', query, ''))
    except Exception:
        return url


def url_hash(url: str) -> str:
    return hashlib.sha256(normalize(url).encode()).hexdigest()
