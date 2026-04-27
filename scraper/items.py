import scrapy


class ArticleItem(scrapy.Item):
    url = scrapy.Field()
    title = scrapy.Field()
    content = scrapy.Field()
    content_markdown = scrapy.Field()
    published_at = scrapy.Field()
    source_id = scrapy.Field()
    topic_id = scrapy.Field()
    ontology = scrapy.Field()
    relevance_threshold = scrapy.Field()
    # Rich metadata
    author = scrapy.Field()
    section = scrapy.Field()
    tags = scrapy.Field()
    images = scrapy.Field()
    main_image = scrapy.Field()
    canonical_url = scrapy.Field()
    word_count = scrapy.Field()
    source_country = scrapy.Field()
    focus_country = scrapy.Field()
    international_pct = scrapy.Field()
    # Set by RelevancePipeline, consumed by StoragePipeline
    relevance_score = scrapy.Field()
    geo_relevant = scrapy.Field()
    status = scrapy.Field()
