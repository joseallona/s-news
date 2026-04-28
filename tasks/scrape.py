import logging
import os
import subprocess
import sys
from pathlib import Path

from celery import shared_task
from django.utils import timezone

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent


@shared_task(bind=True, max_retries=2, default_retry_delay=300)
def scrape_source(self, source_id: int) -> dict:
    """Run the Scrapy spider for a source and dispatch downstream tasks."""
    from apps.sources.models import Source
    from apps.jobs.models import ScrapeJob
    from apps.articles.models import Article

    try:
        source = Source.objects.prefetch_related('topics').get(pk=source_id)
    except Source.DoesNotExist:
        logger.error("Source %d not found", source_id)
        return {}

    topics_with_ontology = [t for t in source.topics.all() if t.ontology]
    if not source.active or not topics_with_ontology:
        logger.warning("Source %d skipped (inactive or no topic with ontology)", source_id)
        return {}

    job = ScrapeJob.objects.create(
        source=source,
        status=ScrapeJob.Status.RUNNING,
        started_at=timezone.now(),
    )

    try:
        result = subprocess.run(
            [
                sys.executable, '-m', 'scrapy', 'crawl', 'news',
                '-a', f'source_id={source_id}',
                '-a', f'job_id={job.id}',
                '-s', 'CLOSESPIDER_ITEMCOUNT=20',
            ],
            env={**os.environ, 'SCRAPY_SETTINGS_MODULE': 'scraper.settings'},
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
        )
    except Exception as exc:
        job.status = ScrapeJob.Status.FAILED
        job.errors = [str(exc)]
        job.finished_at = timezone.now()
        job.save(update_fields=['status', 'errors', 'finished_at'])
        raise self.retry(exc=exc)

    if result.returncode != 0:
        job.status = ScrapeJob.Status.FAILED
        job.errors = [result.stderr[-2000:] if result.stderr else 'non-zero exit']
        job.finished_at = timezone.now()
        job.save(update_fields=['status', 'errors', 'finished_at'])
        logger.error("Spider failed for source %d:\n%s", source_id, result.stderr)
        return {'status': 'failed', 'source_id': source_id}

    source.last_scraped_at = timezone.now()
    source.save(update_fields=['last_scraped_at'])

    # Dispatch stage 3 dedup + rewrite for articles created in this run
    new_ids = list(
        Article.objects.filter(
            source_id=source_id,
            scraped_at__gte=job.started_at,
        ).values_list('id', flat=True)
    )

    from tasks.dedup import semantic_dedup
    from tasks.rewrite import rewrite_article
    from tasks.categorize import maybe_trigger_taxonomy_refresh

    for article_id in new_ids:
        semantic_dedup.delay(article_id)
        rewrite_article.delay(article_id)

    for topic in topics_with_ontology:
        maybe_trigger_taxonomy_refresh(topic.id)

    job.refresh_from_db()
    logger.info("Source %d: saved=%d duplicates=%d", source_id, job.articles_found, job.duplicates_found)
    return {'source_id': source_id, 'saved': job.articles_found, 'duplicates': job.duplicates_found}
