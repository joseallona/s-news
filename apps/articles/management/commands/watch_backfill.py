"""Live CLI visualization of bias backfill progress.

Usage:
  docker compose exec web python3 manage.py watch_backfill
  docker compose exec web python3 manage.py watch_backfill --interval 3
"""
import time
from datetime import datetime, timedelta

from django.core.management.base import BaseCommand
from django.db.models import Q

from apps.articles.models import Article


# ANSI escape codes
CLEAR  = '\033[2J\033[H'
HIDE   = '\033[?25l'
SHOW   = '\033[?25h'
RESET  = '\033[0m'
BOLD   = '\033[1m'
DIM    = '\033[2m'
GREEN  = '\033[32m'
YELLOW = '\033[33m'
CYAN   = '\033[36m'
GREY   = '\033[90m'

BIASES = ['neutral', 'left', 'center', 'right']


def bar(pct: float, width: int = 30, filled_char: str = '█', empty_char: str = '░') -> str:
    n = int(round(pct / 100 * width))
    return filled_char * n + empty_char * (width - n)


def fmt_eta(seconds: float) -> str:
    if seconds <= 0 or seconds == float('inf'):
        return '—'
    td = timedelta(seconds=int(seconds))
    h, rem = divmod(td.seconds, 3600)
    m, s = divmod(rem, 60)
    if td.days > 0:
        return f'{td.days}d {h}h {m}m'
    if h > 0:
        return f'{h}h {m}m'
    if m > 0:
        return f'{m}m {s}s'
    return f'{s}s'


def fmt_pct(part: int, total: int) -> str:
    return f'{(part / total * 100):5.1f}%' if total else '  0.0%'


class Command(BaseCommand):
    help = 'Live progress dashboard for the bias backfill.'

    def add_arguments(self, parser):
        parser.add_argument('--interval', type=int, default=5,
                            help='Refresh interval in seconds (default 5)')

    def handle(self, *args, **options):
        interval = options['interval']

        # Snapshot at start so the rate reflects this run, not historical state
        start_time = time.time()
        start_counts = self._counts()
        start_complete = start_counts['all_four']

        try:
            self.stdout.write(HIDE)
            while True:
                now = time.time()
                counts = self._counts()
                self._render(counts, start_counts, start_complete, start_time, now, interval)
                time.sleep(interval)
        except KeyboardInterrupt:
            pass
        finally:
            self.stdout.write(SHOW)
            self.stdout.write('\n')

    def _counts(self) -> dict:
        qs = Article.objects.filter(status=Article.Status.PUBLISHED)
        agg = {
            'total': qs.count(),
            'all_four': qs.filter(
                ~Q(content_rewritten_neutral='') &
                ~Q(content_rewritten_left='') &
                ~Q(content_rewritten_center='') &
                ~Q(content_rewritten_right='')
            ).count(),
        }
        for b in BIASES:
            agg[b] = qs.exclude(**{f'content_rewritten_{b}': ''}).count()
        return agg

    def _render(self, counts, start_counts, start_complete, start_time, now, interval):
        total = counts['total']
        complete = counts['all_four']
        remaining = total - complete

        elapsed = now - start_time
        delta = complete - start_complete
        rate_per_min = (delta / elapsed * 60) if elapsed > 0 else 0
        eta = (remaining / rate_per_min * 60) if rate_per_min > 0 else float('inf')

        out = []
        out.append(CLEAR)
        out.append(f'{BOLD}{CYAN}S-NEWS · BIAS BACKFILL PROGRESS{RESET}')
        out.append(GREY + '━' * 60 + RESET)
        out.append('')

        # Overall progress
        pct = (complete / total * 100) if total else 0
        bar_color = GREEN if pct > 75 else YELLOW if pct > 25 else CYAN
        out.append(
            f'{BOLD}Complete:{RESET}  {complete:4d} / {total:<4d}  '
            f'{bar_color}{bar(pct)}{RESET}  {pct:5.1f}%'
        )
        out.append('')

        # Per-bias coverage + per-bias rate (delta since session start, articles/min)
        out.append(f'{BOLD}Per-bias coverage:{RESET}     {DIM}rate (this session){RESET}')
        for b in BIASES:
            n = counts[b]
            p = (n / total * 100) if total else 0
            bias_delta = n - start_counts.get(b, 0)
            bias_rate  = (bias_delta / elapsed * 60) if elapsed > 0 else 0
            label = f'{b:<8}'
            out.append(
                f'  {label} {DIM}{bar(p, width=20)}{RESET}  {p:5.1f}%  '
                f'({n}/{total})  {DIM}+{bias_delta}{RESET}  {bias_rate:5.2f}/min'
            )
        out.append('')

        # Overall rate, elapsed, ETA
        out.append(f'{BOLD}Rate:{RESET}      {rate_per_min:5.2f} articles/min (all-four complete)')
        out.append(f'{BOLD}Delta:{RESET}     +{delta} since started')
        out.append(f'{BOLD}Elapsed:{RESET}   {fmt_eta(elapsed)}')
        out.append(f'{BOLD}ETA:{RESET}       {fmt_eta(eta)}')
        out.append('')
        out.append(GREY +
                   f'Last refresh: {datetime.now().strftime("%H:%M:%S")}  '
                   f'(auto-refresh every {interval}s · Ctrl+C to exit)' + RESET)

        self.stdout.write('\n'.join(out))
        self.stdout.flush()
