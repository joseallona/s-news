import logging
from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(queue='rewrite')
def generate_topic_taxonomy(topic_id: int) -> None:
    """Regenerate taxonomy and re-classify all the topic's published articles."""
    from ontology import categorize
    from apps.articles.models import Article

    try:
        cats = categorize.generate_taxonomy(topic_id)
    except RuntimeError as exc:
        logger.error("Taxonomy generation failed for topic %d: %s", topic_id, exc)
        return

    valid_names = {c['name'] for c in cats}
    article_ids = list(
        Article.objects
        .filter(topic_id=topic_id, status=Article.Status.PUBLISHED)
        .values_list('id', flat=True)
    )
    for aid in article_ids:
        classify_article_task.delay(aid)

    logger.info(
        "Topic %d: queued classification for %d articles across %d categories",
        topic_id, len(article_ids), len(valid_names),
    )


@shared_task(queue='rewrite', rate_limit='30/m')
def classify_article_task(article_id: int) -> None:
    from ontology import categorize
    try:
        categorize.classify_article(article_id)
    except Exception as exc:
        logger.warning("Classify failed for article %d: %s", article_id, exc)


def maybe_trigger_taxonomy_refresh(topic_id: int, threshold: int = 150) -> None:
    """Called after a scrape completes. Queues a taxonomy regen if enough new
    articles have been added since the last refresh."""
    from apps.topics.models import Topic
    from apps.articles.models import Article

    topic = Topic.objects.filter(pk=topic_id).first()
    if not topic:
        return

    if not topic.taxonomy_refreshed_at:
        # No prior taxonomy — only run once we have enough articles
        total = Article.objects.filter(topic=topic, status=Article.Status.PUBLISHED).count()
        if total >= threshold:
            generate_topic_taxonomy.delay(topic_id)
        return

    new_count = Article.objects.filter(
        topic=topic,
        status=Article.Status.PUBLISHED,
        scraped_at__gt=topic.taxonomy_refreshed_at,
    ).count()
    if new_count >= threshold:
        logger.info("Topic %d: %d new articles since taxonomy refresh — regenerating", topic_id, new_count)
        generate_topic_taxonomy.delay(topic_id)
