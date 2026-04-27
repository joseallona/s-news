import logging
from django.utils import timezone
from dedup.pipeline import check_and_store, DuplicateFound

logger = logging.getLogger(__name__)


class StoragePipeline:
    def open_spider(self, spider):
        self.articles_saved = 0
        self.articles_duplicates = 0
        self.article_ids = []

    def close_spider(self, spider):
        logger.info(
            "Storage: saved=%d duplicates=%d",
            self.articles_saved, self.articles_duplicates,
        )
        if spider.job_id:
            self._update_job(spider.job_id)

    def process_item(self, item, spider):
        try:
            article_id = check_and_store(
                url=item['url'],
                title=item['title'],
                content=item['content'],
                published_at=item.get('published_at'),
                source_id=item['source_id'],
                topic_id=item['topic_id'],
                relevance_score=item['relevance_score'],
                status=item['status'],
                content_markdown=item.get('content_markdown', ''),
                author=item.get('author', ''),
                section=item.get('section', ''),
                tags=item.get('tags', []),
                images=item.get('images', []),
                main_image=item.get('main_image', ''),
                canonical_url=item.get('canonical_url', ''),
                word_count=item.get('word_count', 0),
                geo_relevant=item.get('geo_relevant', False),
            )
            self.articles_saved += 1
            self.article_ids.append(article_id)
            item['article_id'] = article_id
        except DuplicateFound as exc:
            self.articles_duplicates += 1
            logger.debug("Duplicate skipped: %s", exc)

        return item

    def _update_job(self, job_id):
        from apps.jobs.models import ScrapeJob
        ScrapeJob.objects.filter(pk=job_id).update(
            articles_found=self.articles_saved,
            duplicates_found=self.articles_duplicates,
            finished_at=timezone.now(),
            status=ScrapeJob.Status.COMPLETED,
        )
