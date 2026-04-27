import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task
def semantic_dedup(article_id: int) -> None:
    """Stage 3: compute embedding and check for semantic duplicates."""
    from dedup.semantic import generate_and_store
    generate_and_store(article_id)
