import logging
from django.core.management.base import BaseCommand

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Backfill main_image and images for articles, downloading and storing in MinIO'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=200)
        parser.add_argument('--topic-id', type=int)
        parser.add_argument('--reprocess', action='store_true',
                            help='Re-process articles that already have images (re-upload to MinIO)')

    def handle(self, *args, **options):
        import httpx
        from apps.articles.models import Article
        from scraper.image_store import store, store_many

        qs = Article.objects.all()
        if not options['reprocess']:
            qs = qs.filter(main_image='')
        if options['topic_id']:
            qs = qs.filter(topic_id=options['topic_id'])
        qs = qs.order_by('-scraped_at')[:options['limit']]

        total = qs.count()
        self.stdout.write(f"Backfilling images for {total} articles…")

        ok = failed = skipped = 0

        for article in qs.iterator(chunk_size=20):
            try:
                resp = httpx.get(
                    article.url,
                    timeout=15,
                    follow_redirects=True,
                    headers={'User-Agent': 'Mozilla/5.0 (compatible; snews/1.0)'},
                )
                if resp.status_code >= 400:
                    skipped += 1
                    continue

                raw_main, raw_images = _extract(resp.text, resp.url)

                # Upload to MinIO
                main_image = store(raw_main) if raw_main else ''
                images = store_many(raw_images)

                Article.objects.filter(pk=article.pk).update(
                    main_image=main_image,
                    images=images,
                )
                ok += 1
                if ok % 20 == 0:
                    self.stdout.write(f"  {ok}/{total} done…")

            except Exception as exc:
                logger.debug("Failed %s: %s", article.url, exc)
                failed += 1

        self.stdout.write(self.style.SUCCESS(
            f"Done. Updated: {ok}, skipped: {skipped}, failed: {failed}"
        ))


def _extract(html: str, base_url: str) -> tuple[str, list]:
    import trafilatura
    from scrapy.http import HtmlResponse

    main_image = ''
    images = []
    seen = set()

    try:
        meta = trafilatura.extract_metadata(html)
        if meta and meta.image:
            main_image = str(meta.image)
            seen.add(main_image)
            images.append({'url': main_image, 'alt': '', 'caption': ''})
    except Exception:
        pass

    try:
        response = HtmlResponse(url=str(base_url), body=html, encoding='utf-8')

        if not main_image:
            main_image = response.css('meta[property="og:image"]::attr(content)').get('').strip()
            if main_image:
                seen.add(main_image)
                images.append({'url': main_image, 'alt': '', 'caption': ''})

        for fig in response.css('figure'):
            url = (
                fig.css('img::attr(src)').get('')
                or fig.css('img::attr(data-src)').get('')
            ).strip()
            if not url or url in seen:
                continue
            if any(x in url.lower() for x in ('logo', 'icon', 'pixel', '1x1', 'avatar')):
                continue
            caption = ' '.join(fig.css('figcaption ::text').getall()).strip()
            alt = fig.css('img::attr(alt)').get('').strip()
            if url.startswith('/'):
                from urllib.parse import urljoin
                url = urljoin(str(base_url), url)
            seen.add(url)
            images.append({'url': url, 'alt': alt, 'caption': caption})
    except Exception:
        pass

    return main_image, images[:15]
