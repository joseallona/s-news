"""Benchmark multiple Ollama models on the same article corpus.

Measures, for each model:
  - rewrite latency (mean, median)
  - verifier pass rate
  - similarity score
  - quote-marker preservation rate

Run example:
  python manage.py benchmark_rewriter --models qwen2.5:7b qwen2.5:3b llama3.1:8b \\
      --articles 2416 2487 2812
"""
import logging
import re
import statistics
import time

from django.core.management.base import BaseCommand
from django.conf import settings

from apps.articles.models import Article

logger = logging.getLogger(__name__)

_MARKER_RE = re.compile(r'<QUOTE id="(\d+)"\s*/>')


class Command(BaseCommand):
    help = 'Benchmark Ollama models on a fixed set of articles for the rewriter.'

    def add_arguments(self, parser):
        parser.add_argument('--models', nargs='+', required=True,
                            help='Ollama model names to compare')
        parser.add_argument('--articles', nargs='+', type=int, required=True,
                            help='Article IDs to use as the test corpus')
        parser.add_argument('--bias', default='neutral',
                            help='Bias variant to generate (default: neutral)')
        parser.add_argument('--task', choices=['rewrite', 'classify', 'both'], default='rewrite',
                            help='Which task(s) to benchmark')

    def handle(self, *args, **options):
        from rewriter import extractor, rewrite as rewriter_mod, verifier
        from ontology import categorize

        articles = list(Article.objects.filter(pk__in=options['articles']).select_related('source', 'topic'))
        if not articles:
            self.stderr.write('No matching articles found.')
            return

        original_model = settings.OLLAMA_MODEL
        results: list[dict] = []

        for model in options['models']:
            self.stdout.write(self.style.NOTICE(f'\n=== Model: {model} ==='))
            settings.OLLAMA_MODEL = model

            row = {'model': model, 'rewrite_times': [], 'classify_times': [],
                   'verified': 0, 'similarities': [], 'marker_preserved': 0,
                   'total_quote_markers': 0, 'rewrite_failures': 0,
                   'classify_failures': 0}

            for a in articles:
                self.stdout.write(f'  [{a.id}] {a.title[:60]}…')

                if options['task'] in ('rewrite', 'both'):
                    extracted = extractor.extract(a.content_original)
                    expected_markers = len([m for m in _MARKER_RE.finditer(
                        rewriter_mod._split_and_mark(a.content_original)[0]
                    )])

                    t0 = time.time()
                    try:
                        rewritten = rewriter_mod.generate(
                            content=a.content_original,
                            entities=extracted['entities'],
                            numbers=extracted['numbers'],
                            quotes=extracted['quotes'],
                            bias=options['bias'],
                        )
                    except RuntimeError as exc:
                        self.stdout.write(self.style.WARNING(f'    rewrite FAIL: {exc}'))
                        row['rewrite_failures'] += 1
                        continue
                    elapsed = time.time() - t0
                    row['rewrite_times'].append(elapsed)

                    passed, diff = verifier.run(a.content_original, rewritten,
                                                extracted['entities'], extracted['quotes'])
                    if passed:
                        row['verified'] += 1
                    sim = verifier.similarity(a.content_original, rewritten)
                    row['similarities'].append(sim)

                    # Marker preservation: how many of the original markers survived?
                    found = {int(m.group(1)) for m in _MARKER_RE.finditer(rewritten)}
                    # rewritten has had markers stitched back, so count is via re-running split
                    # Instead measure preservation against the model's raw output is tricky here;
                    # use verifier.check_quotes as a proxy
                    row['total_quote_markers'] += expected_markers
                    if not diff.get('missing_quotes'):
                        row['marker_preserved'] += expected_markers

                    self.stdout.write(
                        f'    rewrite {elapsed:.1f}s  sim={sim:.2f}  '
                        f'{"PASS" if passed else "FAIL"}'
                    )

                if options['task'] in ('classify', 'both'):
                    if not a.topic.categories:
                        self.stdout.write('    classify SKIPPED (no taxonomy)')
                        continue
                    t0 = time.time()
                    try:
                        cat = categorize.classify_article(a.id)
                    except Exception as exc:
                        self.stdout.write(self.style.WARNING(f'    classify FAIL: {exc}'))
                        row['classify_failures'] += 1
                        continue
                    row['classify_times'].append(time.time() - t0)
                    self.stdout.write(f'    classify {row["classify_times"][-1]:.1f}s → {cat}')

            results.append(row)

        settings.OLLAMA_MODEL = original_model

        # Summary table
        self.stdout.write(self.style.SUCCESS('\n\n=== SUMMARY ==='))
        self.stdout.write(
            f"{'model':<22} {'rewrite_med':>11} {'rewrite_mean':>12} {'sim':>6} "
            f"{'verified':>9} {'classify_med':>13}"
        )
        for r in results:
            rt_med  = f'{statistics.median(r["rewrite_times"]):.1f}s' if r['rewrite_times'] else '—'
            rt_mean = f'{statistics.mean(r["rewrite_times"]):.1f}s'   if r['rewrite_times'] else '—'
            sim     = f'{statistics.mean(r["similarities"]):.2f}'     if r['similarities']  else '—'
            verif   = f'{r["verified"]}/{len(r["rewrite_times"])}'    if r['rewrite_times'] else '—'
            ct_med  = f'{statistics.median(r["classify_times"]):.1f}s' if r['classify_times'] else '—'
            self.stdout.write(
                f"{r['model']:<22} {rt_med:>11} {rt_mean:>12} {sim:>6} {verif:>9} {ct_med:>13}"
            )
