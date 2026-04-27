# s-news

Spanish-language news aggregation backend. Scrapes news sources, scores articles for relevance against an ontology, deduplicates, rewrites with editorial-bias variants (left / center / neutral / right), classifies into auto-generated categories, and serves the result through a REST API.

## Stack

- **Django 5** + **DRF** — admin, ORM, models
- **FastAPI** — REST API consumed by the frontend / WordPress integration
- **Scrapy** — scraping pipeline with rotating proxies
- **Celery + Redis** — async tasks (scrape, dedup, rewrite, categorize)
- **PostgreSQL 16 + pgvector** — primary store with vector embeddings
- **Qwen2.5 (7b / 3b) via Ollama** — rewriter and taxonomy generation
- **sentence-transformers** (`paraphrase-multilingual-MiniLM-L12-v2`) — semantic dedup + article classifier
- **spaCy** (`es_core_news_lg`) — NER, dependency parsing for relevance scoring
- **MinIO** — image storage

## Layout

```
api/          FastAPI routes + schemas (consumed by frontend / WP plugin)
apps/         Django apps: articles, sources, topics, jobs
config/       Django settings, Celery config, URLs
dedup/        3-stage deduplication (exact → MinHash → semantic)
docker/       Postgres init scripts, Dockerfile assets
ontology/     Topic ontology generation, scorer, source discovery, categorizer
rewriter/     Article rewrite pipeline with split-and-stitch quote preservation
scraper/      Scrapy spider, pipelines, article classifier (semantic)
tasks/        Celery task definitions
templates/    Django admin overrides
training/     ML training scripts and notebooks (classifier fine-tuning)
```

## Getting started

Prerequisites: Docker Desktop, Ollama running on the host with `qwen2.5:7b` and `qwen2.5:3b` pulled.

```bash
cp .env.example .env       # then fill in SECRET_KEY etc.
docker compose up -d
docker compose exec web python manage.py migrate
docker compose exec web python manage.py createsuperuser
```

- Admin UI: <http://localhost:8000/admin/>
- API: <http://localhost:8001/docs>

## Key features

- **Bias-aware rewriting** — every article generates 4 variants (neutral, left, center, right) using a strong editorial voice prompt
- **Verbatim quote preservation** — split-and-stitch approach: quotes never enter the LLM, only `<QUOTE id="N"/>` markers do
- **Semantic article classifier** — filters non-articles (category pages, contact pages, opinion pieces) before storage, using a centroid-comparison classifier built from prototype examples
- **Auto-generated taxonomy** — when a topic accumulates 150 new articles, the system regenerates its category structure from the actual corpus
- **Hybrid model selection** — fast model (`qwen2.5:3b`) for articles with ≤5 quote markers; default model (`qwen2.5:7b`) otherwise

## Frontend

The Next.js frontend lives in a separate repository: <https://github.com/joseallona/s-news-web>

## License

TBD.
