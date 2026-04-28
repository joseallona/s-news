import os
import subprocess
import sys

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.sources.models import Source
from apps.jobs.models import ScrapeJob


class Command(BaseCommand):
    help = 'Run the news spider for a source'

    def add_arguments(self, parser):
        parser.add_argument('source_id', type=int)

    def handle(self, *args, **options):
        source_id = options['source_id']

        try:
            source = Source.objects.prefetch_related('topics').get(pk=source_id)
        except Source.DoesNotExist:
            raise CommandError(f"Source {source_id} not found")

        if not source.active:
            raise CommandError(f"Source '{source.name}' is inactive")

        topics = list(source.topics.all())
        if not topics:
            raise CommandError(f"Source '{source.name}' is not attached to any topic")
        if not any(t.ontology for t in topics):
            names = ', '.join(t.name for t in topics)
            raise CommandError(
                f"None of the source's topics ({names}) has an ontology. "
                "Run: python manage.py generate_ontology <topic_id>"
            )

        job = ScrapeJob.objects.create(
            source=source,
            status=ScrapeJob.Status.RUNNING,
            started_at=timezone.now(),
        )
        self.stdout.write(f"Starting scrape for '{source.name}' (job {job.id})")

        try:
            result = subprocess.run(
                [
                    sys.executable, '-m', 'scrapy', 'crawl', 'news',
                    '-a', f'source_id={source_id}',
                    '-a', f'job_id={job.id}',
                ],
                env={**os.environ, 'SCRAPY_SETTINGS_MODULE': 'scraper.settings'},
                cwd=os.path.dirname(os.path.dirname(os.path.dirname(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                ))),
            )

            if result.returncode != 0:
                job.status = ScrapeJob.Status.FAILED
                job.errors = [f"Scrapy exited with code {result.returncode}"]
                job.finished_at = timezone.now()
                job.save(update_fields=['status', 'errors', 'finished_at'])
                raise CommandError("Spider failed — check logs above")

        except Exception as exc:
            job.status = ScrapeJob.Status.FAILED
            job.errors = [str(exc)]
            job.finished_at = timezone.now()
            job.save(update_fields=['status', 'errors', 'finished_at'])
            raise

        source.last_scraped_at = timezone.now()
        source.save(update_fields=['last_scraped_at'])

        job.refresh_from_db()
        self.stdout.write(self.style.SUCCESS(
            f"Done. Articles saved: {job.articles_found}"
        ))
