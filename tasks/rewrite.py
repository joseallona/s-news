import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    max_retries=3,
    default_retry_delay=30,
    rate_limit='6/m',       # max 6 rewrites per minute — one at a time given Ollama latency
    queue='rewrite',        # dedicated queue so scrape/dedup tasks aren't blocked
)
def rewrite_article(self, article_id: int) -> None:
    """Rewrite article content using Qwen2.5 via Ollama."""
    try:
        from rewriter.pipeline import run
        run(article_id)
    except Exception as exc:
        logger.error("Rewrite task failed for article %d: %s", article_id, exc)
        raise self.retry(exc=exc, countdown=30)
