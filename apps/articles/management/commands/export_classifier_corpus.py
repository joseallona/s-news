"""Export labeled articles to JSONL for classifier training.

Output format (one example per line):
  {"id": 123, "text": "title + summary + lede (max ~512 tokens)", "label": "Renovables"}

Usage:
  python manage.py export_classifier_corpus --topic Energía --out training/data/corpus_v1.jsonl
"""
import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.articles.models import Article
from apps.topics.models import Topic


def _build_text(article, max_words: int = 250) -> str:
    """Title + summary + first N words of content. Keeps token count manageable."""
    parts = [article.title.strip()]
    if article.summary:
        parts.append(article.summary.strip())
    parts.append(' '.join((article.content_original or '').split()[:max_words]))
    return ' '.join(p for p in parts if p)


class Command(BaseCommand):
    help = 'Export labeled (article, category) pairs as JSONL for classifier training.'

    def add_arguments(self, parser):
        parser.add_argument('--topic', required=True,
                            help='Topic name (e.g. "Energía"). Case-insensitive contains match.')
        parser.add_argument('--out', required=True, type=Path,
                            help='Output JSONL path')
        parser.add_argument('--include-empty-labels', action='store_true',
                            help='Include articles whose category is empty (rare; usually skip)')
        parser.add_argument('--max-words', type=int, default=250)

    def handle(self, *args, **options):
        try:
            topic = Topic.objects.filter(name__icontains=options['topic']).first()
        except Topic.DoesNotExist:
            raise CommandError(f"Topic matching '{options['topic']}' not found")

        if not topic:
            raise CommandError(f"Topic matching '{options['topic']}' not found")

        valid_categories = {c['name'] for c in (topic.categories or [])}
        if not valid_categories:
            raise CommandError(
                f"Topic '{topic.name}' has no categories. Run regenerate_taxonomy first."
            )

        qs = Article.objects.filter(
            topic=topic,
            status=Article.Status.PUBLISHED,
        ).exclude(content_original='')

        if not options['include_empty_labels']:
            qs = qs.exclude(category='')

        out_path: Path = options['out']
        out_path.parent.mkdir(parents=True, exist_ok=True)

        n_written = 0
        skipped_invalid = 0
        per_label_counts: dict = {}

        with out_path.open('w', encoding='utf-8') as fh:
            for a in qs.iterator(chunk_size=200):
                if a.category and a.category not in valid_categories:
                    skipped_invalid += 1
                    continue
                example = {
                    'id': a.id,
                    'text': _build_text(a, max_words=options['max_words']),
                    'label': a.category,
                }
                fh.write(json.dumps(example, ensure_ascii=False) + '\n')
                n_written += 1
                per_label_counts[a.category] = per_label_counts.get(a.category, 0) + 1

        self.stdout.write(self.style.SUCCESS(f'Wrote {n_written} examples → {out_path}'))
        if skipped_invalid:
            self.stdout.write(self.style.WARNING(
                f'Skipped {skipped_invalid} articles with categories not in current taxonomy'
            ))
        self.stdout.write('Per-label counts:')
        for label, n in sorted(per_label_counts.items(), key=lambda kv: -kv[1]):
            self.stdout.write(f'  {label:<30} {n:>4}')
