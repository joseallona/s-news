from django.core.management.base import BaseCommand

from apps.articles.models import Article
from scraper.article_classifier import is_article


class Command(BaseCommand):
    help = 'Delete articles that fail the semantic article classifier.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Print what would be deleted without deleting anything.',
        )
        parser.add_argument(
            '--batch-size', type=int, default=50,
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        batch_size = options['batch_size']

        qs = Article.objects.only('id', 'title', 'content_original').order_by('id')
        total = qs.count()
        self.stdout.write(f'Scanning {total} articles…')

        to_delete = []
        passed = 0

        for i in range(0, total, batch_size):
            batch = list(qs[i:i + batch_size])
            for article in batch:
                text = article.content_original or ''
                if is_article(text):
                    passed += 1
                else:
                    to_delete.append(article.id)
                    if dry_run:
                        self.stdout.write(
                            self.style.WARNING(f'  [{article.id}] {article.title[:80]}')
                        )

            self.stdout.write(f'  {min(i + batch_size, total)}/{total}', ending='\r')
            self.stdout.flush()

        self.stdout.write('')
        self.stdout.write(f'Pass: {passed}  |  Fail: {len(to_delete)}')

        if not to_delete:
            self.stdout.write(self.style.SUCCESS('Nothing to delete.'))
            return

        if dry_run:
            self.stdout.write(self.style.WARNING(f'Dry run — {len(to_delete)} would be deleted.'))
            return

        deleted, _ = Article.objects.filter(id__in=to_delete).delete()
        self.stdout.write(self.style.SUCCESS(f'Deleted {deleted} articles.'))
