# TheNewLayer

**Self-hosted tech-intelligence platform.** Scrapes 130+ curated sources
(tech news, embedded/IoT trade press, maker-scale defense tech, and arXiv),
classifies every article with an LLM, detects emerging trends by clustering
embeddings, and generates startup ideas grounded in what's actually
happening — all readable in a clean, newspaper-style UI with semantic
search over the whole archive.

## Features

- **Scrapers** — RSS, HTML, and Playwright scrapers with full-content
  enrichment, image/video extraction, and automatic deactivation of
  failing sources. Sources are seeded and synced from one text file.
- **AI classification** — every article gets a domain (AI/ML, Software
  Engineering, Embedded Systems, CS Theory, Defense Tech, General Tech),
  tags, a summary, and two 1–10 scores: **novelty** (how new is this,
  really?) and **commercial potential** (is there money here?).
- **arXiv archive** — `scripts/arxiv_backfill.py` harvests months of papers
  per category via the official API (abstract as summary, zero LLM cost),
  and papers fetch their full text + figures on demand when opened.
- **Semantic search** — pgvector embeddings (free local MiniLM by default,
  OpenAI optional) over the entire archive, with keyword fallback.
- **Trends** — daily greedy cosine clustering of recent articles; heat =
  mean novelty × log₂(cluster size); overlapping clusters refresh existing
  trends instead of duplicating; expired trends are cleaned automatically.
- **Startup ideas** — generate → self-critique pipeline per hot trend, plus
  on-demand generation for any topic. Combine or delete ideas, and export
  any idea (with its trend + source articles) as a deep-dive markdown
  prompt for a stronger AI.
- **Runtime AI settings** — switch provider (Groq / Claude / OpenAI) and
  models from the ⚙ menu in the UI without restarting; API keys stay in
  `.env`.
- **UI** — Next.js 16 + Tailwind v4, light/dark editorial theme with a
  🌙/☀️ toggle.

## Stack

FastAPI · Celery + Redis · PostgreSQL + pgvector · SQLAlchemy (async) +
Alembic · Next.js 16 + TanStack Query + Tailwind v4 · Docker Compose.
LLM calls work with Groq (free tier), Anthropic, or OpenAI.

## Quickstart

Requirements: Docker + Docker Compose.

```bash
git clone <your-repo-url> && cd TheNewLayer
cp .env.example .env
# Edit .env:
#   - set POSTGRES_PASSWORD / REDIS_PASSWORD / SECRET_KEY to your own values
#     (keep CELERY_BROKER_URL / CELERY_RESULT_BACKEND in sync with REDIS_PASSWORD)
#   - add at least GROQ_API_KEY (free: https://console.groq.com/keys)
docker compose up -d --build
```

| Service   | URL                        |
|-----------|----------------------------|
| Web UI    | http://localhost:3000      |
| API docs  | http://localhost:8008/docs |
| Flower    | http://localhost:5555      |

On first startup the backend creates the schema, seeds ~135 sources from
`Backend/thenewlayer_sources.txt`, and Celery Beat starts scraping. Articles
appear within minutes; classification speed depends on your LLM tier
(Groq free tier ≈ 4 articles/min). Trends run daily at 00:30 UTC and ideas
at 01:00 UTC — or press **Detect now** / **Generate from trends** in the UI.

### Optional: backfill an arXiv archive

```bash
docker exec theNewLayer_backend python scripts/arxiv_backfill.py --months 12
```

Pulls up to 1,000 papers per category per month (7 CS categories by
default), embeds them locally for search, and backdates them so they don't
flood the news feed. Safe to re-run; respects arXiv rate limits.

## Database migrations (Alembic)

Fresh databases are created automatically at startup. For schema *changes*,
use Alembic (configuration in `Backend/alembic.ini` + `Backend/migrations/`):

```bash
# apply pending migrations
docker exec theNewLayer_backend alembic upgrade head

# after editing models: generate a new migration, review it, apply it
docker exec theNewLayer_backend alembic revision --autogenerate -m "what changed"
docker exec theNewLayer_backend alembic upgrade head

# adopting an existing pre-Alembic database
docker exec theNewLayer_backend alembic stamp head
```

## Tests

168 offline tests (no network needed):

```bash
cd Backend
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest                                        # full suite
python -m pytest --ignore=tests/test_playwright_scraper.py   # skip browser tests
```

## Project layout

```
Backend/
  app/api/          REST endpoints (articles, trends, ideas, sources, settings…)
  app/agents/       Celery tasks: scraping, classification, trends, ideas
  app/scrapers/     RSS / HTML / Playwright scrapers + pure extraction helpers
  app/services/     LLM, embeddings, clustering, runtime settings, cache
  app/models/       SQLAlchemy models
  migrations/       Alembic migrations
  scripts/          arXiv backfill, cleanup utilities, live scraper checks
  thenewlayer_sources.txt   the source list (edit + restart to apply)
Frontend/
  app/              Next.js pages (feed, article, trends, ideas, sources, search)
  components/       UI components
  lib/              typed API client, prompt builders
```

## Things to know before deploying publicly

This project is built for personal / self-hosted use. If you expose it to
the internet: add authentication and rate limiting (the AI endpoints spend
your LLM quota), put nginx + HTTPS in front, and **show summaries + links
instead of full article text for news content** — republishing scraped
articles verbatim is a copyright problem. arXiv content is fine to display
with attribution.
<img width="2559" height="1269" alt="image" src="https://github.com/user-attachments/assets/b08d106a-01a4-417e-a51d-2fc89d1b4a53" />
<img width="2556" height="1258" alt="image" src="https://github.com/user-attachments/assets/472535fb-270a-457a-ab15-bab471345179" />


