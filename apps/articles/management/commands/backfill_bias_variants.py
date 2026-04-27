import logging
import time

from django.core.management.base import BaseCommand
from django.db import connection, OperationalError, DatabaseError

from apps.articles.models import Article
from rewriter import extractor, rewrite as rewriter
from rewriter.rewrite import VALID_BIASES

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Generate any missing bias variants for every approved article.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=0,
                            help='Process at most N articles (0 = no limit)')
        parser.add_argument('--bias', default='all',
                            help=f'Single bias to backfill, or "all": {VALID_BIASES}')
        parser.add_argument('--dry-run', action='store_true',
                            help='Print what would be processed without running')

    def handle(self, *args, **options):
        bias_arg = options['bias']
        if bias_arg != 'all' and bias_arg not in VALID_BIASES:
            self.stderr.write(f'Invalid --bias: {bias_arg}')
            return

        target_biases = list(VALID_BIASES) if bias_arg == 'all' else [bias_arg]

        qs = (
            Article.objects
            .filter(status=Article.Status.PUBLISHED)
            .exclude(content_original='')
            .select_related('source')
            .order_by('id')
        )
        total = qs.count()
        self.stdout.write(f'Scanning {total} approved articles for missing variants…')

        # Materialize the IDs up-front, then re-fetch each article inside the loop
        # with a fresh DB connection. This avoids "server closed the connection"
        # errors when long LLM calls keep the cursor idle.
        article_ids = list(qs.values_list('pk', flat=True))
        connection.close()

        processed = 0
        skipped = 0
        failed = 0
        start = time.time()
        limit = options['limit']

        for aid in article_ids:
            try:
                article = (
                    Article.objects
                    .select_related('source', 'topic')
                    .get(pk=aid)
                )
            except (OperationalError, DatabaseError) as exc:
                self.stderr.write(self.style.WARNING(f'  DB error fetching {aid}: {exc} — reconnecting'))
                connection.close()
                continue
            missing = [
                b for b in target_biases
                if not (getattr(article, f'content_rewritten_{b}', '') or '').strip()
            ]
            if not missing:
                skipped += 1
                continue

            if options['dry_run']:
                self.stdout.write(f'  [{article.id}] missing: {missing}')
                processed += 1
                if limit and processed >= limit:
                    break
                continue

            self.stdout.write(f'  [{article.id}] generating {missing}…')
            extracted = extractor.extract(article.content_original)
            update: dict = {}
            try:
                for bias in missing:
                    content = rewriter.generate(
                        content=article.content_original,
                        entities=extracted['entities'],
                        numbers=extracted['numbers'],
                        quotes=extracted['quotes'],
                        bias=bias,
                    )
                    title = rewriter.generate_title(
                        article.title, source_name=article.source.name, bias=bias,
                    )
                    update[f'content_rewritten_{bias}'] = content
                    update[f'title_rewritten_{bias}']   = title
                    if bias == 'neutral':
                        update['content_rewritten'] = content
                        update['title_rewritten']   = title
            except RuntimeError as exc:
                self.stderr.write(self.style.WARNING(
                    f'    failed [{article.id}]: {exc}'
                ))
                failed += 1
                continue

            update['rewrite_status'] = Article.RewriteStatus.APPROVED

            # Save with a small retry, in case the connection went stale during the LLM call
            for attempt in (1, 2):
                try:
                    Article.objects.filter(pk=article.pk).update(**update)
                    break
                except (OperationalError, DatabaseError) as exc:
                    self.stderr.write(self.style.WARNING(
                        f'    DB save attempt {attempt} failed for {article.pk}: {exc}'
                    ))
                    connection.close()  # force reconnect on retry
                    if attempt == 2:
                        failed += 1
                        break
            processed += 1

            elapsed = time.time() - start
            rate = processed / elapsed if elapsed else 0
            self.stdout.write(
                f'    done [{article.id}] · processed={processed} skipped={skipped} '
                f'failed={failed} · rate={rate:.2f}/s'
            )

            if limit and processed >= limit:
                break

        self.stdout.write(self.style.SUCCESS(
            f'\nDone. processed={processed} skipped={skipped} failed={failed} '
            f'total_time={time.time() - start:.0f}s'
        ))
