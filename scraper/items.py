import scrapy


class ArticleItem(scrapy.Item):
    url = scrapy.Field()
    title = scrapy.Field()
    content = scrapy.Field()
    content_markdown = scrapy.Field()
    published_at = scrapy.Field()
    source_id = scrapy.Field()
    # List of {topic_id, ontology, relevance_threshold, focus_country, international_pct}
    # — RelevancePipeline scores against each and picks the best.
    candidate_topics = scrapy.Field()
    # Resolved by RelevancePipeline; consumed by StoragePipeline.
    topic_id = scrapy.Field()
    # Rich metadata
    author = scrapy.Field()
    section = scrapy.Field()
    tags = scrapy.Field()
    images = scrapy.Field()
    main_image = scrapy.Field()
    canonical_url = scrapy.Field()
    word_count = scrapy.Field()
    source_country = scrapy.Field()
    # Set by RelevancePipeline, consumed by StoragePipeline
    relevance_score = scrapy.Field()
    geo_relevant = scrapy.Field()
    status = scrapy.Field()
