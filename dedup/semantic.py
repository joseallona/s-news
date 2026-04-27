import logging

logger = logging.getLogger(__name__)

# Cosine distance threshold: 1 - similarity. 0.08 ≈ similarity > 0.92
_DISTANCE_THRESHOLD = 0.08
_MODEL_NAME = 'paraphrase-multilingual-MiniLM-L12-v2'
_model = None


def _get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(_MODEL_NAME)
        logger.info("Loaded embedding model: %s", _MODEL_NAME)
    return _model


def embed(text: str) -> list[float]:
    return _get_model().encode(text, normalize_embeddings=True).tolist()


def generate_and_store(article_id: int) -> None:
    """
    Compute and persist the embedding for an article, then run semantic
    duplicate check. Called as a Celery task in Step 5.
    """
    from apps.articles.models import Article

    try:
        article = Article.objects.get(pk=article_id)
    except Article.DoesNotExist:
        logger.warning("Article %d not found", article_id)
        return

    embedding = embed(f"{article.title} {article.content_original}")
    Article.objects.filter(pk=article_id).update(embedding=embedding)
    article.embedding = embedding

    canonical_id = _find_duplicate(article_id, article.topic_id, embedding)
    if canonical_id:
        Article.objects.filter(pk=article_id).update(
            status=Article.Status.DUPLICATE,
            canonical_id=canonical_id,
        )
        logger.info("Article %d marked duplicate of %d", article_id, canonical_id)


def _find_duplicate(article_id: int, topic_id: int, embedding: list[float]) -> int | None:
    from apps.articles.models import Article
    from pgvector.django import CosineDistance

    return (
        Article.objects.filter(
            topic_id=topic_id,
            status__in=[Article.Status.PUBLISHED, Article.Status.PENDING_REVIEW],
        )
        .exclude(pk=article_id)
        .exclude(embedding=None)
        .annotate(distance=CosineDistance('embedding', embedding))
        .filter(distance__lt=_DISTANCE_THRESHOLD)
        .order_by('distance', 'scraped_at')
        .values_list('id', flat=True)
        .first()
    )
