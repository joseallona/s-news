# TESTING.md

All manual and automated tests for the s-news project, organized by step.

---

## Prerequisites

All commands run inside the web container unless noted otherwise.

```bash
docker compose exec web <command>
```

---

## Auto-discovery (Topic → Sources → Scrape)

### Full automated flow

1. Rebuild the image (trafilatura added):
```bash
make build && docker compose up -d
```

2. Create a Topic in Django admin (`http://localhost:8000/admin/topics/topic/add/`):
   - Name: `Energía Renovable`
   - Description: `Noticias sobre energía solar, eólica e hidroeléctrica en América Latina`
   - Save

3. The Celery worker will automatically:
   - Generate the ontology (~15–30s)
   - Discover 5–10 news sources (~15–30s)

4. Reload the Topic in admin — the **Ontología** field should now show pill badges and the **Fuentes descubiertas** inline table should list inactive sources.

5. Review the suggested sources. For each one you want to activate:
   - Click the source link
   - Set `active = True`
   - Save → an immediate scrape is dispatched automatically

6. Monitor scrape progress:
```bash
docker compose logs celery --tail=50
```

7. Check results at `http://localhost:8000/admin/articles/article/`

### Verify discovery ran (Django shell)
```bash
docker compose exec web python manage.py shell
```
```python
from apps.topics.models import Topic
from apps.sources.models import Source

topic = Topic.objects.latest('created_at')
print("Ontology keys:", list(topic.ontology.keys()))
print("Sources discovered:", Source.objects.filter(topic=topic).count())
print("Active sources:", Source.objects.filter(topic=topic, active=True).count())
```

### Re-run discovery manually (if Celery was down at creation time)
```bash
# Via admin: select topic → action "Redescubrir fuentes (async)"

# Or via shell:
docker compose exec web python manage.py shell
```
```python
from tasks.discover import generate_ontology_and_discover
generate_ontology_and_discover.delay(<topic_id>)
```

### Verify first-activation scrape
1. Activate a source in admin
2. Check immediately:
```bash
docker compose logs celery --tail=20 | grep "First activation"
```
Expected: `First activation of source '<name>' — immediate scrape queued`

3. A ScrapeJob should appear within seconds at `http://localhost:8000/admin/jobs/scrapejob/`

---

## Step 1 — Environment & Models

**Verify containers are healthy:**
```bash
docker compose ps
```
Expected: `db`, `redis`, `ollama`, `web`, `celery`, `celery-beat` all `Up`.

**Verify pgvector extension is active:**
```bash
docker compose exec db psql -U snews -c "SELECT * FROM pg_extension WHERE extname = 'vector';"
```
Expected: one row returned.

**Verify Django admin is accessible:**
- Open `http://localhost:8000/admin`
- Log in with the superuser created via `make setup`

**Verify all models appear in admin:**
- Topics, Sources, Proxies, Articles, Scrape Jobs, API Keys

---

## Step 2 — Ontology Generator

**Prerequisite:** Ollama model must be pulled.
```bash
make pull-model
# Pulls qwen2.5:14b (~9GB). Run once and wait.
```

**Test via management command:**
```bash
docker compose exec web python manage.py generate_ontology <topic_id>
```
Expected: prints JSON ontology with `core_terms`, `entities`, `related_concepts`, `exclusion_terms`, `relevance_weights`.

**Force regeneration:**
```bash
docker compose exec web python manage.py generate_ontology <topic_id> --force
```

**Test via Django admin:**
1. Create a Topic with a description (e.g. *"Energía renovable en América Latina"*)
2. Select it in the Topic list
3. Run action: **Generate ontology from description**
4. Reload the topic — `ontology` field should be populated

**Verify ontology scorer manually (Django shell):**
```bash
docker compose exec web python manage.py shell
```
```python
from apps.topics.models import Topic
from ontology import scorer

topic = Topic.objects.get(pk=1)
text = "México aprueba nueva ley de energía solar para reducir emisiones"
print(scorer.score(text, topic.ontology))
# Expected: float between 0.0 and 1.0
```

---

## Step 3 — Scrapy Spider

**Prerequisite:** A Topic with a generated ontology and at least one Source must exist.

**Minimum source `scrape_config`:**
```json
{
  "article_links": "a.article-link-selector",
  "title": "h1.title-selector",
  "content": "div.content-selector",
  "published_at": "time",
  "published_at_attr": "datetime"
}
```

**Run spider for a source:**
```bash
docker compose exec web python manage.py scrape_source <source_id>
```
Expected output:
```
Starting scrape for '<source name>' (job <id>)
Done. Articles saved: N
```

**Verify articles in admin:**
- Open `http://localhost:8000/admin/articles/article/`
- Check `relevance_score`, `status` (published vs pending_review)

**Verify ScrapeJob was created:**
- Open `http://localhost:8000/admin/jobs/scrapejob/`
- Status should be `completed`, `articles_found` > 0

**Test proxy rotation (if proxies are loaded):**
```bash
docker compose exec web python manage.py shell
```
```python
from apps.sources.models import Proxy
print(Proxy.objects.filter(active=True).count())
# Proxies with fail_count >= 5 should be inactive after bad responses
```

---

## Step 4 — Deduplication Engine

### Stage 1 — Exact URL dedup

Run the same source twice and verify no duplicate articles are created:
```bash
docker compose exec web python manage.py scrape_source <source_id>
docker compose exec web python manage.py scrape_source <source_id>
```
Expected: second run reports `Articles saved: 0`, `duplicates_found` > 0 in the ScrapeJob.

**Verify URL normalization (Django shell):**
```bash
docker compose exec web python manage.py shell
```
```python
from dedup.exact import url_hash, normalize
# These should produce the same hash
url_a = "https://example.com/article?utm_source=twitter&id=123"
url_b = "https://example.com/article?id=123"
assert url_hash(url_a) == url_hash(url_b), "Tracking params not stripped"
print("OK")
```

### Stage 2 — MinHash near-duplicate

**Verify LSH index is populated after a scrape:**
```bash
docker compose exec web python manage.py shell
```
```python
from dedup.minhash import _lsh
lsh = _lsh()
# Should return keys (url_hashes) for all indexed articles
print(list(lsh.keys())[:5])
```

**Test near-duplicate detection:**
```python
from dedup.minhash import find_duplicate, add

text_a = "El gobierno aprueba nueva ley de energía solar en México"
text_b = "El gobierno aprueba una nueva legislación de energía solar en México"  # paraphrase

# First add text_a as if it were already stored
add(text_a, key="test-key-a")

# Now check if text_b is flagged as near-duplicate
result = find_duplicate(text_b, key="test-key-b")
print(result)  # Expected: "test-key-a"
```

**Rebuild LSH index from DB (use after Redis flush):**
```bash
docker compose exec web python manage.py rebuild_lsh
```

### Stage 3 — Semantic dedup

> Stage 3 is triggered asynchronously by Celery (Step 5). Test after Step 5 is complete.

**Manually trigger semantic check for a single article (Django shell):**
```bash
docker compose exec web python manage.py shell
```
```python
from dedup.semantic import generate_and_store
generate_and_store(article_id=<id>)
# Check the article's status and canonical_id in admin
```

---

## Step 5 — Celery Scheduler

**After model change, run migrations:**
```bash
make makemigrations
make migrate
```

### Verify Celery workers are running
```bash
docker compose logs celery --tail=20
docker compose logs celery-beat --tail=20
```
Expected: no errors, beat shows "Scheduler: Sending due task..." periodically.

### Verify periodic task is auto-created when a source is saved

1. Create or save a Source in Django admin
2. Open `http://localhost:8000/admin/django_celery_beat/periodictask/`
3. A task named `scrape_source_<id>` should exist with the source's interval

### Run a scrape manually via admin

1. Select a source in the Source list
2. Run action: **Run scrape now (async)**
3. Check `http://localhost:8000/admin/jobs/scrapejob/` — a new job should appear with status `running` then `completed`

### Verify stage 3 (semantic dedup) is dispatched

After a scrape completes, check Celery logs for semantic_dedup tasks:
```bash
docker compose logs celery --tail=50 | grep semantic_dedup
```

### Trigger semantic dedup manually (Django shell)
```bash
docker compose exec web python manage.py shell
```
```python
from tasks.dedup import semantic_dedup
semantic_dedup.delay(<article_id>)
# Check article embedding and status in admin after a few seconds
```

### Verify periodic task is disabled when source is deactivated

1. Set a source to `active=False` in admin
2. Check the periodic task — it should have `enabled=False`

---

## Step 6 — Rewriting Pipeline

**Prerequisite:** Ollama model must be pulled (`make pull-model`).

### Test synchronously via management command
```bash
docker compose exec web python manage.py rewrite_article <article_id>
```
Expected output:
```
Rewriting article <id>: <title>...
Done. Status: approved, similarity score: 0.52
```

Force re-rewrite of an already approved article:
```bash
docker compose exec web python manage.py rewrite_article <article_id> --force
```

### Inspect result in Django admin
1. Open `http://localhost:8000/admin/articles/article/<id>/`
2. Check fields:
   - `rewrite_status` → `approved` or `failed`
   - `rewrite_score` → should be between 0.3 and 0.7
   - `rewrite_verified` → True if all entities and quotes preserved
   - `rewrite_diff_json` → populated only on failure, shows what was missing

### Test via Celery task (async)
```bash
docker compose exec web python manage.py shell
```
```python
from tasks.rewrite import rewrite_article
rewrite_article.delay(<article_id>)
# Monitor: docker compose logs celery --tail=30
```

### Test extraction manually (Django shell)
```bash
docker compose exec web python manage.py shell
```
```python
from rewriter.extractor import extract

text = """La presidenta Claudia Sheinbaum anunció ayer en Ciudad de México
que México invertirá 5,000 millones de pesos en energía solar.
"Este es un paso histórico para el país", declaró ante la prensa."""

result = extract(text)
print(result)
# Expected:
# {
#   'entities': ['Claudia Sheinbaum', 'Ciudad de México', 'México'],
#   'numbers': ['5,000', '000'],
#   'quotes': ['Este es un paso histórico para el país']
# }
```

### Verify similarity band
```python
from rewriter.verifier import similarity

original = "El gobierno aprueba nueva ley de energía solar en México"
too_similar = "El gobierno aprueba una nueva ley de energía solar en México"
very_different = "Los gatos duermen en el tejado durante la tarde"

print(similarity(original, too_similar))    # Expected: > 0.7 (too similar)
print(similarity(original, very_different)) # Expected: < 0.3 (too different)
```

### Queue rewrite for all pending articles (Django shell)
```python
from apps.articles.models import Article
from tasks.rewrite import rewrite_article

ids = Article.objects.filter(
    status=Article.Status.PUBLISHED,
    rewrite_status=Article.RewriteStatus.PENDING,
).values_list('id', flat=True)

for article_id in ids:
    rewrite_article.delay(article_id)

print(f"Queued {len(ids)} rewrites")
```

---

## Step 7 — Django Admin Polish

### Admin branding
- Open `http://localhost:8000/admin/`
- Header should read **s-news**, index title **Panel de Control**

### Article review workflow

**Review queue filter:**
1. Open `http://localhost:8000/admin/articles/article/`
2. In the right sidebar, click **Cola de revisión → Pendiente de revisión**
3. Only articles with `status=pending_review` should appear

**Status color badges:**
- Published → green
- Pending review → orange
- Duplicate → grey
- Rejected → red

**Rewrite badge column:**
- ✅ Approved, ❌ Failed, ⏳ Processing, 🕐 Pending

**Diff view:**
1. Open any article with `rewrite_status=failed`
2. The **Resultado de verificación** field should list what failed (missing entities, quotes, similarity score)
3. The **Contenido reescrito** section has a green background, original has grey

**Actions available in article list:**
- Aprobar → Publicado
- Rechazar artículos
- Encolar reescritura
- Aprobar reescritura manualmente

### Topic ontology display
1. Open any topic with a generated ontology
2. The **Ontología** field should show coloured pill badges per category (terms, entities, etc.)

### Job monitor
1. Open `http://localhost:8000/admin/jobs/scrapejob/`
2. Each job shows: coloured status badge, article count, duration (e.g. `42s` or `1m 30s`)
3. Failed jobs show error log in the detail view

### API Key generation
1. Open `http://localhost:8000/admin/jobs/apikey/add/`
2. Enter a name (e.g. "WordPress - mysite.com") and save
3. A yellow warning message should appear with the raw key — copy it immediately
4. The `key_hash` field in the saved record should be a 64-char hex string, not the raw key

---

## Step 8 — FastAPI / WordPress API

**Start the API service (if not already up):**
```bash
docker compose up -d api
```

### Interactive docs
Open `http://localhost:8001/docs` — Swagger UI with all endpoints.

### Health check (no auth required)
```bash
curl http://localhost:8001/health
# Expected: {"status":"ok"}
```

### Generate an API key
1. Open `http://localhost:8000/admin/jobs/apikey/add/`
2. Enter a name and save — copy the raw key from the warning message
3. Export it for testing:
```bash
export API_KEY=<your_raw_key>
```

### List topics
```bash
curl -H "Authorization: Bearer $API_KEY" http://localhost:8001/topics
```
Expected: JSON array of active topics with article counts.

### List articles
```bash
# All published articles (default page size 20)
curl -H "Authorization: Bearer $API_KEY" http://localhost:8001/articles

# Filter by topic ID
curl -H "Authorization: Bearer $API_KEY" "http://localhost:8001/articles?topic_id=1"

# Filter by topic name (partial, case-insensitive)
curl -H "Authorization: Bearer $API_KEY" "http://localhost:8001/articles?topic_name=energía"

# Minimum relevance score
curl -H "Authorization: Bearer $API_KEY" "http://localhost:8001/articles?min_relevance=0.7"

# Pagination
curl -H "Authorization: Bearer $API_KEY" "http://localhost:8001/articles?page=2&page_size=10"

# Date range
curl -H "Authorization: Bearer $API_KEY" \
  "http://localhost:8001/articles?published_after=2025-01-01T00:00:00"
```

Expected response structure:
```json
{
  "count": 42,
  "page": 1,
  "page_size": 20,
  "total_pages": 3,
  "results": [
    {
      "id": 1,
      "title": "...",
      "url": "https://...",
      "content": "...",
      "summary": "",
      "published_at": "2025-04-01T10:00:00Z",
      "scraped_at": "2025-04-01T11:00:00Z",
      "source_name": "El País",
      "topic_name": "Energía renovable",
      "relevance_score": 0.82,
      "rewrite_approved": true
    }
  ]
}
```

### Get single article
```bash
curl -H "Authorization: Bearer $API_KEY" http://localhost:8001/articles/1
```

### Verify auth is enforced
```bash
curl http://localhost:8001/articles
# Expected: 403 Forbidden (no credentials)

curl -H "Authorization: Bearer invalid-key" http://localhost:8001/articles
# Expected: 401 Unauthorized
```

### Verify content field returns rewritten when approved
```bash
# Find an article with rewrite_status=approved in admin, note its ID
curl -H "Authorization: Bearer $API_KEY" http://localhost:8001/articles/<id>
# rewrite_approved should be true, content should differ from original
```
