from django.core.management.base import BaseCommand, CommandError
from apps.articles.models import Article


class Command(BaseCommand):
    help = 'Rewrite a single article synchronously (for testing)'

    def add_arguments(self, parser):
        parser.add_argument('article_id', type=int)
        parser.add_argument('--force', action='store_true', help='Rewrite even if already approved')

    def handle(self, *args, **options):
        article_id = options['article_id']

        try:
            article = Article.objects.get(pk=article_id)
        except Article.DoesNotExist:
            raise CommandError(f"Article {article_id} not found")

        if article.rewrite_status == Article.RewriteStatus.APPROVED and not options['force']:
            self.stdout.write(self.style.WARNING("Already approved. Use --force to rewrite again."))
            return

        self.stdout.write(f"Rewriting article {article_id}: {article.title[:60]}...")

        from rewriter.pipeline import run
        run(article_id)

        article.refresh_from_db()
        status = article.rewrite_status
        score = article.rewrite_score

        if status == Article.RewriteStatus.APPROVED:
            self.stdout.write(self.style.SUCCESS(f"Done. Status: {status}, similarity score: {score:.2f}"))
        else:
            self.stdout.write(self.style.ERROR(f"Failed. Status: {status}"))
            if article.rewrite_diff_json:
                import json
                self.stdout.write(json.dumps(article.rewrite_diff_json, ensure_ascii=False, indent=2))
