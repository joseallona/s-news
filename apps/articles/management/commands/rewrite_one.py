from django.core.management.base import BaseCommand, CommandError

from apps.articles.models import Article
from rewriter.rewrite import VALID_BIASES


class Command(BaseCommand):
    help = 'Rewrite a single article and save it — view result at /article/<id>'

    def add_arguments(self, parser):
        parser.add_argument('article_id', type=int)
        parser.add_argument('--force', action='store_true',
                            help='Re-run even if a rewrite already exists')
        parser.add_argument('--bias', default='all',
                            help=f'Bias variant to generate: all | {" | ".join(VALID_BIASES)}')

    def handle(self, *args, **options):
        article_id = options['article_id']
        bias_arg = options['bias']

        if bias_arg != 'all' and bias_arg not in VALID_BIASES:
            raise CommandError(f"--bias must be 'all' or one of {VALID_BIASES}")

        biases = list(VALID_BIASES) if bias_arg == 'all' else [bias_arg]

        try:
            article = Article.objects.get(pk=article_id)
        except Article.DoesNotExist:
            raise CommandError(f'Article {article_id} not found')

        self.stdout.write(f'Rewriting [{article_id}] {article.title[:70]}…')

        from rewriter import extractor, rewrite as rewriter, verifier

        extracted = extractor.extract(article.content_original)
        self.stdout.write(
            f'  Extracted: {len(extracted["entities"])} entities, '
            f'{len(extracted["numbers"])} numbers, {len(extracted["quotes"])} quotes'
        )

        update: dict = {}
        for bias in biases:
            self.stdout.write(f'  → bias={bias}')
            try:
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
            except RuntimeError as exc:
                raise CommandError(f"Rewrite failed for bias={bias}: {exc}")

            update[f'content_rewritten_{bias}'] = content
            update[f'title_rewritten_{bias}']   = title

            # Mirror neutral into the legacy active fields
            if bias == 'neutral':
                update['content_rewritten'] = content
                update['title_rewritten']   = title

        # Verification only against neutral if it was generated
        if 'neutral' in biases:
            passed, diff = verifier.run(
                original=article.content_original,
                rewritten=update['content_rewritten_neutral'],
                entities=extracted['entities'],
                quotes=extracted['quotes'],
            )
            score = diff.get('similarity', {}).get('score') if diff else verifier.similarity(
                article.content_original, update['content_rewritten_neutral']
            )
            update['rewrite_verified'] = passed
            update['rewrite_score'] = score
            update['rewrite_diff_json'] = diff or None

        update['rewrite_status'] = Article.RewriteStatus.APPROVED
        Article.objects.filter(pk=article_id).update(**update)

        self.stdout.write(self.style.SUCCESS(
            f'\nView at: http://localhost:3000/article/{article_id}?bias=right'
        ))
