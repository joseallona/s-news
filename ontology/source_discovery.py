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


def _is_reachable(url: str) -> bool:
    import httpx
    try:
        r = httpx.head(url, timeout=8, follow_redirects=True,
                       headers={"User-Agent": "Mozilla/5.0 (compatible; snews/1.0)"})
        if r.status_code == 405:
            r = httpx.get(url, timeout=8, follow_redirects=True,
                          headers={"User-Agent": "Mozilla/5.0 (compatible; snews/1.0)"})
        return r.status_code < 400
    except Exception:
        return False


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

    domestic = []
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
            domestic.append({**source, "country": focus, "relevance_score": s})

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
                domestic.append(entry)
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

    domestic.sort(key=lambda x: x["relevance_score"], reverse=True)
    international.sort(key=lambda x: x["relevance_score"], reverse=True)

    # Build candidate list: fill domestic first, pad with international if needed
    candidates = domestic[:limit]
    if len(candidates) < MIN_DOMESTIC or not focus:
        remaining = limit - len(candidates)
        candidates += international[:remaining]

    # Cap buffer before reachability checks
    candidates = candidates[: limit * 2]

    if check_reachability and candidates:
        candidates = _filter_reachable(candidates)

    return candidates[:limit]


def _filter_reachable(candidates: list[dict]) -> list[dict]:
    reachable = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(_is_reachable, c["url"]): c for c in candidates}
        for future in as_completed(futures):
            c = futures[future]
            try:
                ok = future.result()
            except Exception:
                ok = False
            if ok:
                reachable.append(c)
            else:
                logger.debug("Dropping unreachable: %s", c["url"])
    reachable.sort(key=lambda x: (x.get("country", "INT") != "INT", x["relevance_score"]), reverse=True)
    return reachable
