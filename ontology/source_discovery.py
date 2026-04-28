"""
Deterministic source discovery — no LLM required.

Priority order when focus_country is set:
  1. Country catalog sources (domestic outlets)
  2. Subject-matched sources from the same country
  3. International sources that cover the focus country (country in their `countries` list)
  4. Pure international sources (only if domestic count < MIN_DOMESTIC)
"""
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

from ontology.source_catalog import (
    ADJACENT_SUBJECTS,
    COUNTRY_CATALOG,
    KEYWORD_TO_SUBJECT,
    SUBJECT_CATALOG,
)

logger = logging.getLogger(__name__)

W_TOPICAL = 0.40
W_FRESHNESS = 0.25
W_AUTHORITY = 0.20
W_DENSITY = 0.15

T_DISCARD = 0.25
MIN_DOMESTIC = 5  # minimum domestic sources before falling back to international

_FRESHNESS = {"news": 0.90, "agency": 0.95, "blog": 0.70, "academic": 0.50, "government": 0.60}


def _subjects_from_ontology(ontology: dict) -> list[str]:
    subjects: set[str] = set()
    all_terms = (
        ontology.get("core_terms", [])
        + ontology.get("entities", [])
        + ontology.get("related_concepts", [])
    )
    for term in all_terms:
        term_lower = term.lower()
        for keyword, subject in KEYWORD_TO_SUBJECT.items():
            if keyword in term_lower or term_lower in keyword:
                subjects.add(subject)
                subjects.update(ADJACENT_SUBJECTS.get(subject, []))
    return list(subjects) if subjects else ["general"]


def _topical_score(source: dict, subjects: list[str], terms: list[str]) -> float:
    text = f"{source.get('name', '')} {source.get('domain', '')}".lower()
    subject_hit = any(s.replace(" ", "") in text.replace(" ", "") for s in subjects)
    term_hits = sum(1 for t in terms if t.lower() in text) / max(len(terms), 1)
    return min((0.6 if subject_hit else 0.0) + term_hits * 0.4, 1.0)


def _score(source: dict, subjects: list[str], terms: list[str]) -> float:
    return round(
        W_TOPICAL * _topical_score(source, subjects, terms)
        + W_FRESHNESS * _FRESHNESS.get(source.get("type", "news"), 0.5)
        + W_AUTHORITY * source.get("authority", 0.5)
        + W_DENSITY * 0.5,
        4,
    )


_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
_PROBE_HEADERS = {
    "User-Agent": _BROWSER_UA,
    "Accept": "text/html,application/xhtml+xml,*/*",
    "Accept-Language": "es,en;q=0.5",
}
_PROBE_TIMEOUT = 15
# Anti-bot statuses that indicate the URL exists; the Scrapy spider with proxies
# can usually get through where this lightweight probe cannot.
_ANTIBOT_STATUSES = {403, 429, 503}


def _probe(url: str) -> tuple[bool, str]:
    """Return (reachable, note). note is empty on success, otherwise a short reason."""
    import httpx
    try:
        r = httpx.head(url, timeout=_PROBE_TIMEOUT, follow_redirects=True, headers=_PROBE_HEADERS)
        if r.status_code == 405 or r.status_code in _ANTIBOT_STATUSES:
            r = httpx.get(url, timeout=_PROBE_TIMEOUT, follow_redirects=True, headers=_PROBE_HEADERS)
        if r.status_code < 400:
            return True, ''
        if r.status_code in _ANTIBOT_STATUSES:
            return True, ''  # anti-bot — Scrapy with proxies will handle it
        return False, f'HTTP {r.status_code}'
    except httpx.TimeoutException:
        return False, 'timeout'
    except httpx.HTTPError as exc:
        return False, f'{type(exc).__name__}'
    except Exception as exc:
        return False, f'{type(exc).__name__}: {str(exc)[:60]}'


def _is_reachable(url: str) -> bool:
    return _probe(url)[0]


def discover(
    ontology: dict,
    focus_country: str = '',
    existing_domains: set[str] | None = None,
    limit: int = 15,
    check_reachability: bool = True,
) -> list[dict]:
    existing_domains = existing_domains or set()
    subjects = _subjects_from_ontology(ontology)
    if "general" not in subjects:
        subjects.append("general")

    all_terms = ontology.get("core_terms", []) + ontology.get("entities", [])
    seen: set[str] = set(existing_domains)

    tier1_country = []     # COUNTRY_CATALOG[focus] — always include if focus set
    tier2_domestic = []    # SUBJECT_CATALOG entries with focus in countries
    international = []
    focus = focus_country.upper() if focus_country and focus_country.upper() != 'INT' else ''

    # --- Tier 1: country catalog (domestic outlets) ---
    if focus:
        for source in COUNTRY_CATALOG.get(focus, []):
            domain = source["domain"]
            if domain in seen:
                continue
            seen.add(domain)
            s = _score(source, subjects, all_terms)
            tier1_country.append({**source, "country": focus, "relevance_score": s})

    # --- Tier 2: subject catalog, filtered by focus country ---
    for subject in subjects:
        for source in SUBJECT_CATALOG.get(subject, []):
            domain = source["domain"]
            if domain in seen:
                continue
            source_countries = [c.upper() for c in source.get("countries", [])]
            s = _score(source, subjects, all_terms)
            if s < T_DISCARD:
                continue
            entry = {**source, "relevance_score": s}
            if focus and focus in source_countries:
                entry["country"] = focus
                tier2_domestic.append(entry)
                seen.add(domain)
            elif not focus:
                entry["country"] = source_countries[0].upper() if source_countries else ''
                international.append(entry)
                seen.add(domain)
            else:
                # International source — only add if domestic pool is thin
                entry["country"] = source_countries[0].upper() if source_countries else 'INT'
                international.append(entry)
                seen.add(domain)

    tier1_country.sort(key=lambda x: x["relevance_score"], reverse=True)
    tier2_domestic.sort(key=lambda x: x["relevance_score"], reverse=True)
    international.sort(key=lambda x: x["relevance_score"], reverse=True)

    # Build candidate list:
    # 1) ALL Tier 1 catalog entries for the focus country (these are the curated
    #    domestic outlets — never let topic-keyword scoring squeeze them out)
    # 2) then Tier 2 subject-matched domestic, sorted by score
    # 3) then international, only if the domestic pool is thin or no focus is set
    candidates = list(tier1_country)
    candidates += tier2_domestic[: max(limit - len(candidates), 0)]
    if len(candidates) < MIN_DOMESTIC or not focus:
        remaining = limit - len(candidates)
        candidates += international[:remaining]

    # Cap buffer before reachability checks
    candidates = candidates[: limit * 2]

    if check_reachability and candidates:
        candidates = _annotate_reachability(candidates)
    else:
        for c in candidates:
            c['reachable'] = True
            c['discovery_note'] = ''

    return candidates[:limit]


def _annotate_reachability(candidates: list[dict]) -> list[dict]:
    """Probe every candidate. Annotate each with `reachable` and `discovery_note`.
    Does NOT filter — callers can decide what to do with unreachable entries
    (e.g. create as inactive sources for manual review)."""
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(_probe, c["url"]): c for c in candidates}
        for future in as_completed(futures):
            c = futures[future]
            try:
                ok, note = future.result()
            except Exception as exc:
                ok, note = False, f'{type(exc).__name__}'
            c['reachable'] = ok
            c['discovery_note'] = '' if ok else f'unreachable: {note}'
            if not ok:
                logger.info("Probe failed for %s — %s (will create as inactive)", c["url"], note)
    # Sort: reachable first, then domestic, then by score
    candidates.sort(
        key=lambda x: (x['reachable'], x.get("country", "INT") != "INT", x["relevance_score"]),
        reverse=True,
    )
    return candidates
