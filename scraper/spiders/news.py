import json
import logging
from urllib.parse import urlparse

import scrapy
from dateutil import parser as dateparser

from scraper.items import ArticleItem

logger = logging.getLogger(__name__)


class NewsSpider(scrapy.Spider):
    name = 'news'

    def __init__(self, source_id=None, job_id=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if source_id is None:
            raise ValueError("source_id is required")
        self.source_id = int(source_id)
        self.job_id = int(job_id) if job_id else None
        self._bootstrap()

    def _bootstrap(self):
        from apps.sources.models import Source
        source = Source.objects.prefetch_related('topics').get(pk=self.source_id)
        self.source = source
        self.config = source.scrape_config
        self.source_country = source.country or ''
        # Build the candidate-topic list once. RelevancePipeline picks the best topic
        # per article from this list.
        self.candidate_topics = [
            {
                'topic_id': t.id,
                'ontology': t.ontology,
                'relevance_threshold': t.relevance_threshold,
                'focus_country': t.focus_country or '',
                'international_pct': t.international_pct,
            }
            for t in source.topics.all()
            if t.ontology
        ]
        if not self.candidate_topics:
            raise ValueError(f"Source {self.source_id} has no topic with an ontology")

    def start_requests(self):
        yield scrapy.Request(self.source.url, callback=self.parse_listing)
        for url in self.config.get('sections', []):
            yield scrapy.Request(url, callback=self.parse_listing)

    def parse_listing(self, response):
        link_sel = self.config.get('article_links')
        if link_sel:
            links = response.css(f'{link_sel}::attr(href)').getall()
        else:
            base = urlparse(response.url).netloc
            links = [
                href for href in response.css('a::attr(href)').getall()
                if href and (href.startswith('/') or urlparse(href).netloc == base)
            ]
        if not links:
            logger.warning("No article links found on %s", response.url)

        for href in links:
            yield response.follow(href, callback=self.parse_article)

        next_sel = self.config.get('next_page')
        if next_sel:
            next_url = response.css(f'{next_sel}::attr(href)').get()
            if next_url:
                yield response.follow(next_url, callback=self.parse_listing)

    def parse_article(self, response):
        title = self._css_text(response, 'title') or self._trafilatura_title(response)
        content = self._css_content(response) or self._trafilatura_content(response)

        if not title or not content:
            logger.debug("Skipping %s — missing title or content", response.url)
            return

        from scraper.article_classifier import is_article
        if not is_article(content):
            logger.debug("Skipping %s — classified as non-article", response.url)
            return

        content_markdown = self._trafilatura_markdown(response) or ''
        metadata = self._extract_metadata(response)
        images = self._extract_images(response, metadata.get('main_image', ''))

        # Store images in MinIO
        from scraper.image_store import store, store_many
        main_image = store(metadata.get('main_image', ''))
        images = store_many(images)

        yield ArticleItem(
            url=response.url,
            title=title.strip(),
            content=content.strip(),
            content_markdown=content_markdown.strip(),
            published_at=self._date(response),
            source_id=self.source_id,
            candidate_topics=self.candidate_topics,
            source_country=self.source_country,
            author=metadata.get('author', ''),
            section=metadata.get('section', ''),
            tags=metadata.get('tags', []),
            images=images,
            main_image=main_image,
            canonical_url=metadata.get('canonical_url', ''),
            word_count=len(content.split()),
        )

    # ------------------------------------------------------------------ #
    # Content extraction                                                   #
    # ------------------------------------------------------------------ #

    def _css_text(self, response, field):
        sel = self.config.get(field)
        if not sel:
            return None
        return ' '.join(response.css(f'{sel}::text').getall()).strip() or None

    def _css_content(self, response):
        sel = self.config.get('content')
        if not sel:
            return None
        container = response.css(sel)
        if not container:
            return None
        paragraphs = [p.strip() for p in container.css('p::text, p *::text').getall() if p.strip()]
        if paragraphs:
            return '\n\n'.join(paragraphs)
        return ' '.join(container.css('::text').getall()).strip() or None

    def _trafilatura_content(self, response):
        try:
            import trafilatura
            return trafilatura.extract(response.text, include_comments=False, include_tables=False)
        except Exception as exc:
            logger.debug("trafilatura plain failed on %s: %s", response.url, exc)
            return None

    def _trafilatura_markdown(self, response):
        """Extract content preserving heading structure as Markdown."""
        try:
            import trafilatura
            return trafilatura.extract(
                response.text,
                include_comments=False,
                include_tables=True,
                output_format='markdown',
                no_fallback=False,
            )
        except Exception as exc:
            logger.debug("trafilatura markdown failed on %s: %s", response.url, exc)
            return None

    def _trafilatura_title(self, response):
        try:
            import trafilatura
            meta = trafilatura.extract_metadata(response.text)
            if meta and meta.title:
                return meta.title
        except Exception:
            pass
        return response.css('h1::text').get('').strip() or None

    # ------------------------------------------------------------------ #
    # Metadata extraction                                                  #
    # ------------------------------------------------------------------ #

    def _extract_metadata(self, response) -> dict:
        meta = {}

        # 1. Schema.org JSON-LD — highest quality source
        schema = self._schema_org(response)
        if schema:
            meta['author'] = _coerce_str(schema.get('author', ''))
            meta['section'] = schema.get('articleSection', '')
            tags = schema.get('keywords', [])
            meta['tags'] = [t.strip() for t in tags.split(',')] if isinstance(tags, str) else (tags or [])
            meta['og_description'] = schema.get('description', '')
            img = schema.get('image', '')
            if isinstance(img, dict):
                meta['main_image'] = img.get('url', '')
            elif isinstance(img, list) and img:
                first = img[0]
                meta['main_image'] = first.get('url', '') if isinstance(first, dict) else str(first)
            elif isinstance(img, str):
                meta['main_image'] = img

        # 2. OG / meta tags — reliable fallback
        if not meta.get('author'):
            meta['author'] = (
                response.css('meta[name="author"]::attr(content)').get('')
                or response.css('meta[property="article:author"]::attr(content)').get('')
            ).strip()

        if not meta.get('section'):
            meta['section'] = response.css('meta[property="article:section"]::attr(content)').get('').strip()

        if not meta.get('tags'):
            meta['tags'] = [
                t.strip() for t in response.css('meta[property="article:tag"]::attr(content)').getall()
                if t.strip()
            ]

        if not meta.get('main_image'):
            meta['main_image'] = response.css('meta[property="og:image"]::attr(content)').get('').strip()

        # 3. trafilatura metadata — fallback for author / tags
        try:
            import trafilatura
            tmeta = trafilatura.extract_metadata(response.text)
            if tmeta:
                if not meta.get('author') and tmeta.author:
                    meta['author'] = tmeta.author
                if not meta.get('tags') and tmeta.tags:
                    meta['tags'] = list(tmeta.tags)
                if not meta.get('section') and tmeta.categories:
                    meta['section'] = tmeta.categories[0] if tmeta.categories else ''
        except Exception:
            pass

        # 4. Canonical URL
        canonical = response.css('link[rel="canonical"]::attr(href)').get('').strip()
        if canonical:
            meta['canonical_url'] = response.urljoin(canonical) if canonical.startswith('/') else canonical
        else:
            meta['canonical_url'] = ''

        return meta

    def _schema_org(self, response) -> dict:
        for raw in response.css('script[type="application/ld+json"]::text').getall():
            try:
                data = json.loads(raw)
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if item.get('@type') in (
                        'NewsArticle', 'Article', 'WebPage',
                        'ReportageNewsArticle', 'BlogPosting',
                    ):
                        return item
            except (json.JSONDecodeError, AttributeError):
                pass
        return {}

    # ------------------------------------------------------------------ #
    # Image extraction                                                     #
    # ------------------------------------------------------------------ #

    def _extract_images(self, response, og_image: str) -> list:
        images = []
        seen_urls = set()

        def _add(url, alt='', caption=''):
            if not url:
                return
            url = response.urljoin(url) if url.startswith('/') else url
            if url in seen_urls:
                return
            # Skip tiny icons, logos, tracking pixels
            lower = url.lower()
            if any(x in lower for x in ('logo', 'icon', 'pixel', 'tracking', 'avatar', '1x1', 'spacer')):
                return
            seen_urls.add(url)
            images.append({'url': url, 'alt': alt.strip(), 'caption': caption.strip()})

        # OG main image first
        if og_image:
            _add(og_image, alt='', caption='')

        # Figure elements with captions (most reliable for editorial images)
        for fig in response.css('figure'):
            img_url = (
                fig.css('img::attr(src)').get('')
                or fig.css('img::attr(data-src)').get('')
                or fig.css('img::attr(data-lazy-src)').get('')
            )
            caption = ' '.join(fig.css('figcaption ::text').getall()).strip()
            alt = fig.css('img::attr(alt)').get('').strip()
            _add(img_url, alt=alt, caption=caption)

        # Content-area images (if few figures found)
        if len(images) < 3:
            content_sel = self.config.get('content', 'article, .article, .post, main')
            for img in response.css(f'{content_sel} img'):
                url = img.attrib.get('src') or img.attrib.get('data-src', '')
                alt = img.attrib.get('alt', '')
                _add(url, alt=alt)

        return images[:15]

    # ------------------------------------------------------------------ #
    # Date extraction                                                      #
    # ------------------------------------------------------------------ #

    def _date(self, response):
        # 1. Schema.org
        schema = self._schema_org(response)
        if schema.get('datePublished'):
            try:
                return dateparser.parse(schema['datePublished'])
            except (ValueError, OverflowError):
                pass

        # 2. Configured CSS selector
        sel = self.config.get('published_at')
        if sel:
            el = response.css(sel)
            if el:
                attr = self.config.get('published_at_attr', 'datetime')
                raw = el.attrib.get(attr) if attr else el.css('::text').get()
                if raw:
                    try:
                        return dateparser.parse(raw.strip(), dayfirst=True)
                    except (ValueError, OverflowError):
                        pass

        # 3. Common time/meta tags
        for selector in (
            'time[datetime]::attr(datetime)',
            'meta[property="article:published_time"]::attr(content)',
            'meta[name="date"]::attr(content)',
        ):
            raw = response.css(selector).get('')
            if raw:
                try:
                    return dateparser.parse(raw.strip())
                except (ValueError, OverflowError):
                    pass

        return None


# ------------------------------------------------------------------ #
# Helpers                                                              #
# ------------------------------------------------------------------ #

def _coerce_str(value) -> str:
    if isinstance(value, dict):
        return value.get('name', '')
    if isinstance(value, list):
        return ', '.join(
            v.get('name', '') if isinstance(v, dict) else str(v)
            for v in value
        )
    return str(value) if value else ''
