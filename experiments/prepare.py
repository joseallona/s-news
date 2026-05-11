"""
Frozen data prep — run once to export sample articles from the DB.

Usage (inside Docker where deps + DB are available):
    docker compose exec web python experiments/prepare.py

Writes experiments/data/sample_articles.json.
Do not modify this file as part of experiments — it is fixed infrastructure.
"""
import json
import os
import sys
from pathlib import Path

# Project root on path so Django can resolve apps
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.local')

import django
django.setup()

from apps.articles.models import Article

SAMPLE_SIZE = 25


_INDEX_URL_FRAGMENTS = (
    '/terminos', '/ayuda/', '/about/', '/normas-', '/privacidad',
    '/politica-de-privacidad', '/politica-de-cookies',
    '/turismo/', '/salud/', '/rural', '/agricultura/', '/inversiones/',
    '/tier-1-reports/', '/clima/', '/insights/', '/seccion/',
    '/publicidad', '/rankings/', '/espana-v2/', '-v2/',
    '/tags/', '/especiales/', 'france24.com/es/',
    '/recetas', '/noticias-energia',
    'infobae.com/economist/',
)

_INDEX_URL_SUFFIXES = (
    '/notas-de-prensa',       # bare category, no article slug
    '/negocios-e-industrias', # bare category
    '/analisis-y-opinion',    # bare opinion section
    '/sociedad',              # section page
    '/deportes',              # sports section
    '/ultimas-noticias',      # latest news section
    '/en',                    # English homepage
    '/seguros',               # insurance section
)

MIN_WORDS = 200


def _is_index_page(content: str, url: str = '') -> bool:
    """True if content looks like a topic/tag/legal page rather than a real article."""
    if url:
        if any(f in url for f in _INDEX_URL_FRAGMENTS):
            return True
        path = url.split('?')[0].rstrip('/')
        if any(path.endswith(s) for s in _INDEX_URL_SUFFIXES):
            return True
    lines = [l for l in content.splitlines() if l.strip()]
    if not lines:
        return True
    total_words = sum(len(l.split()) for l in lines)
    if total_words < MIN_WORDS:
        return True
    avg_words_per_line = total_words / len(lines)
    return avg_words_per_line < 18


qs = (
    Article.objects
    .filter(
        content_original__isnull=False,
        rewrite_status='approved',
    )
    .exclude(content_original='')
    .order_by('-published_at')
    .values('id', 'title', 'url', 'content_original')
)

articles = [a for a in qs if not _is_index_page(a['content_original'], a.get('url', ''))][:SAMPLE_SIZE]
if not articles:
    print("No approved articles found — try relaxing the filter.", file=sys.stderr)
    sys.exit(1)

out = Path(__file__).parent / 'data' / 'sample_articles.json'
out.write_text(json.dumps(articles, ensure_ascii=False, indent=2))
print(f"Wrote {len(articles)} articles to {out}")
