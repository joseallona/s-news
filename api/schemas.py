from datetime import datetime
from pydantic import BaseModel


class ArticleOut(BaseModel):
    id: int
    title: str
    title_original: str
    title_rewritten: str
    url: str
    canonical_url: str
    content: str
    content_original: str
    content_rewritten: str
    content_markdown: str
    summary: str
    author: str
    section: str
    tags: list[str]
    images: list[dict]
    main_image: str
    word_count: int
    reading_time: int
    published_at: datetime | None
    scraped_at: datetime
    source_name: str
    topic_name: str
    relevance_score: float
    rewrite_approved: bool
    available_biases: list[str]
    title_variants:   dict[str, str]
    content_variants: dict[str, str]
    category: str
    pin_order: int | None
    pinned_until: datetime | None


class PaginatedArticles(BaseModel):
    count: int
    page: int
    page_size: int
    total_pages: int
    results: list[ArticleOut]


class TopicOut(BaseModel):
    id: int
    name: str
    description: str
    article_count: int
    categories: list[dict]
