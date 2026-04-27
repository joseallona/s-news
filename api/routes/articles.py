import math
from datetime import datetime

from fastapi import APIRouter, Depends, Query, HTTPException
from django.utils import timezone

from api.auth import require_api_key
from api.schemas import ArticleOut, PaginatedArticles

router = APIRouter()

_MAX_PAGE_SIZE = 100
_VALID_BIASES = ('neutral', 'left', 'center', 'right')


def _bias_variant(article, bias: str) -> tuple[str, str]:
    """Return (title, content) for the requested bias, falling back to neutral, then legacy."""
    title = getattr(article, f'title_rewritten_{bias}', '') or ''
    content = getattr(article, f'content_rewritten_{bias}', '') or ''
    if not content:
        title = article.title_rewritten_neutral or article.title_rewritten or ''
        content = article.content_rewritten_neutral or article.content_rewritten or ''
    return title, content


def _serialize(article, bias: str = 'neutral') -> ArticleOut:
    bias_title, bias_content = _bias_variant(article, bias)
    use_rewrite = (
        article.rewrite_status == 'approved'
        and bool(bias_content)
    )
    available = [
        b for b in _VALID_BIASES
        if (getattr(article, f'content_rewritten_{b}', '') or '').strip()
    ]
    title_variants = {
        b: (getattr(article, f'title_rewritten_{b}', '') or '') for b in available
    }
    content_variants = {
        b: (getattr(article, f'content_rewritten_{b}', '') or '') for b in available
    }
    return ArticleOut(
        id=article.id,
        title=bias_title if use_rewrite and bias_title else article.title,
        title_original=article.title,
        title_rewritten=bias_title,
        url=article.url,
        canonical_url=article.canonical_url or '',
        content=bias_content if use_rewrite else article.content_original,
        content_original=article.content_original or '',
        content_rewritten=bias_content,
        content_markdown=article.content_markdown or '',
        summary=article.summary or '',
        author=article.author or '',
        section=article.section or '',
        tags=article.tags or [],
        images=article.images or [],
        main_image=article.main_image or (article.images[0]['url'] if article.images else ''),
        word_count=article.word_count or 0,
        reading_time=article.reading_time,
        published_at=article.published_at,
        scraped_at=article.scraped_at,
        source_name=article.source.name,
        topic_name=article.topic.name,
        relevance_score=article.relevance_score,
        rewrite_approved=use_rewrite,
        available_biases=available,
        title_variants=title_variants,
        content_variants=content_variants,
        category=article.category or '',
        pin_order=article.pin_order,
        pinned_until=article.pinned_until,
    )


def _ordered_qs(qs):
    """
    Sort: active pins first (by pin_order asc), then relevance desc, then time desc.
    An active pin is one where pinned_until is null or in the future.
    Uses Python-level sort after fetching to handle the mixed-key ordering cleanly.
    """
    from django.db.models import Case, When, Value, IntegerField
    now = timezone.now()
    return qs.annotate(
        is_pinned=Case(
            When(pin_order__isnull=False, pinned_until__isnull=True, then=Value(1)),
            When(pin_order__isnull=False, pinned_until__gt=now, then=Value(1)),
            default=Value(0),
            output_field=IntegerField(),
        )
    ).order_by('-is_pinned', 'pin_order', '-relevance_score', '-published_at')


@router.get('', response_model=PaginatedArticles)
def list_articles(
    _key=Depends(require_api_key),
    topic_id: int | None = Query(None),
    topic_name: str | None = Query(None),
    min_relevance: float = Query(0.0, ge=0.0, le=1.0),
    published_after: datetime | None = Query(None),
    published_before: datetime | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=_MAX_PAGE_SIZE),
    bias: str = Query('neutral'),
    category: str | None = Query(None),
):
    if bias not in _VALID_BIASES:
        raise HTTPException(status_code=400, detail=f'Invalid bias. Must be one of {_VALID_BIASES}')
    from apps.articles.models import Article

    qs = (
        Article.objects
        .filter(status=Article.Status.PUBLISHED, relevance_score__gte=min_relevance)
        .select_related('source', 'topic')
    )

    if topic_id is not None:
        qs = qs.filter(topic_id=topic_id)
    if topic_name is not None:
        qs = qs.filter(topic__name__icontains=topic_name)
    if category is not None:
        qs = qs.filter(category__iexact=category)
    if published_after:
        qs = qs.filter(published_at__gte=published_after)
    if published_before:
        qs = qs.filter(published_at__lte=published_before)

    qs = _ordered_qs(qs)
    count = qs.count()
    offset = (page - 1) * page_size

    return PaginatedArticles(
        count=count,
        page=page,
        page_size=page_size,
        total_pages=math.ceil(count / page_size) if count else 1,
        results=[_serialize(a, bias) for a in qs[offset: offset + page_size]],
    )


@router.get('/{article_id}', response_model=ArticleOut)
def get_article(
    article_id: int,
    _key=Depends(require_api_key),
    bias: str = Query('neutral'),
):
    if bias not in _VALID_BIASES:
        raise HTTPException(status_code=400, detail=f'Invalid bias. Must be one of {_VALID_BIASES}')
    from apps.articles.models import Article

    try:
        article = (
            Article.objects
            .select_related('source', 'topic')
            .get(pk=article_id, status=Article.Status.PUBLISHED)
        )
    except Article.DoesNotExist:
        raise HTTPException(status_code=404, detail='Article not found')

    return _serialize(article, bias)
