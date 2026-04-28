import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    max_retries=1,             # one retry then FAILED — don't pile up retries on pathological articles
    default_retry_delay=60,
    rate_limit='6/m',
    queue='rewrite',
    soft_time_limit=270,       # SoftTimeLimitExceeded raised inside the task at 270s
    time_limit=300,            # hard kill at 300s (5 min) — caps the slow tail
)
def rewrite_article(self, article_id: int) -> None:
    """Rewrite article content using Qwen2.5 via Ollama. Capped at 5 min wall time."""
    try:
        from rewriter.pipeline import run
        run(article_id)
    except Exception as exc:
        logger.error("Rewrite task failed for article %d: %s", article_id, exc)
        raise self.retry(exc=exc, countdown=60)
