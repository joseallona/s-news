import logging
from dedup import exact, minhash

logger = logging.getLogger(__name__)


class DuplicateFound(Exception):
    pass


def check_and_store(
    url: str,
    title: str,
    content: str,
    published_at,
    source_id: int,
    topic_id: int,
    relevance_score: float,
    status: str,
    content_markdown: str = '',
    author: str = '',
    section: str = '',
    tags: list = None,
    images: list = None,
    main_image: str = '',
    canonical_url: str = '',
    word_count: int = 0,
    geo_relevant: bool = False,
) -> int:
    from apps.articles.models import Article
    from django.db import IntegrityError

    hash_ = exact.url_hash(url)

    # Stage 1a — exact URL hash
    if Article.objects.filter(url_hash=hash_).exists():
        raise DuplicateFound(f"exact:{hash_}")

    # Stage 1b — canonical URL (catches same article scraped via different URL)
    if canonical_url and canonical_url != url:
        canonical_hash = exact.url_hash(canonical_url)
        if Article.objects.filter(url_hash=canonical_hash).exists():
            raise DuplicateFound(f"canonical:{canonical_hash}")

    # Stage 2 — MinHash near-duplicate
    text = f"{title} {content}"
    duplicate_key = minhash.find_duplicate(text, key=hash_)
    if duplicate_key:
        raise DuplicateFound(f"minhash:{duplicate_key}")

    # Persist
    try:
        article = Article.objects.create(
            url=url,
            url_hash=hash_,
            title=title,
            content_original=content,
            content_markdown=content_markdown,
            published_at=published_at,
            source_id=source_id,
            topic_id=topic_id,
            relevance_score=relevance_score,
            status=status,
            author=author,
            section=section,
            tags=tags or [],
            images=images or [],
            main_image=main_image,
            canonical_url=canonical_url,
            word_count=word_count,
            geo_relevant=geo_relevant,
        )
    except IntegrityError:
        raise DuplicateFound(f"race:{hash_}")

    sig = minhash.add(text, key=hash_)
    Article.objects.filter(pk=article.id).update(minhash_signature=sig)

    return article.id
