# SignalForge — Project Specification

> Tech intelligence platform that scrapes 100+ sources, classifies content with AI agents, and generates actionable startup ideas.

**Stack:** Python (FastAPI) · Next.js · PostgreSQL + pgvector · Redis · Celery · LangGraph · Docker  
**Target:** Mid-level engineer building solo or small team  
**Estimated total time:** 8–12 weeks part-time

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Architecture](#2-architecture)
3. [Phase 1 — Docker Environment](#3-phase-1--docker-environment)
4. [Phase 2 — Database & Models](#4-phase-2--database--models)
5. [Phase 3 — Scraper Pipeline](#5-phase-3--scraper-pipeline)
6. [Phase 4 — AI Agent Orchestra](#6-phase-4--ai-agent-orchestra)
   7. [Phase 5 — FastAPI Backend](#7-phase-5--fastapi-backend)
8. [Phase 6 — Next.js Frontend](#8-phase-6--nextjs-frontend)
9. [Phase 7 — Startup Idea Generator](#9-phase-7--startup-idea-generator)
10. [Phase 8 — Polish & Deploy](#10-phase-8--polish--deploy)
11. [File Structure](#11-file-structure)
12. [Environment Variables](#12-environment-variables)
13. [Definition of Done](#13-definition-of-done)

---

## 1. Project Overview

### What it does
SignalForge continuously monitors 100+ tech sources (blogs, newsletters, papers, forums), uses AI agents to classify and score each article, detects emerging trends, and surfaces startup ideas a solo developer could realistically build and monetize.

### Core user flows
1. **Discovery** — User opens the site and sees a feed of today's most important tech developments, classified by domain and ranked by novelty
2. **Deep dive** — User clicks a trend and sees all related articles, the AI's analysis, and commercial potential score
3. **Startup ideas** — User visits the Ideas section and sees AI-generated startup concepts tied to real recent trends, with market analysis and suggested tech stack
4. **Search** — User searches semantically (e.g. "ESP32 + AI" returns related articles even if those exact words aren't in the title)

### What makes it different
- Ideas are grounded in *current* real articles, not just the model's training data (RAG)
- Each idea links back to the source articles that inspired it
- Covers embedded systems + hardware trends which most tech aggregators ignore
- Startup ideas include estimated time-to-MVP, revenue model, and difficulty rating

---

## 2. Architecture

```
┌─────────────┐     ┌─────────────────────────────────────────┐
│   Browser   │────▶│            Nginx :80                    │
└─────────────┘     └──────────┬──────────────┬───────────────┘
                               │              │
                    ┌──────────▼───┐  ┌────────▼──────────┐
                    │  Next.js     │  │  FastAPI           │
                    │  :3000       │  │  :8000             │
                    └─────────────-┘  └────────┬───────────┘
                                               │
                    ┌──────────────────────────▼────────────┐
                    │           Redis :6379                  │
                    │      (broker + cache + sessions)       │
                    └──────┬──────────────┬─────────────────┘
                           │              │
              ┌────────────▼──┐  ┌────────▼──────────┐
              │ Celery Worker │  │   Celery Beat      │
              │ (AI Agents)   │  │   (Scheduler)      │
              └───────┬───────┘  └────────────────────┘
                      │
              ┌───────▼──────────────────────────────┐
              │   PostgreSQL + pgvector :5432         │
              │   articles · sources · ideas          │
              │   embeddings · jobs · users           │
              └──────────────────────────────────────┘
```

### AI Agent Pipeline
```
Celery Beat (every 6h)
      │
      ▼
[Scraper Agent]
  ├── RSS sources     → feedparser (fast, no browser)
  ├── HTML sources    → httpx + BeautifulSoup
  └── JS sources      → Playwright + Chromium
      │
      ▼ (one task per new article)
[Classifier Agent]  ← LangGraph
  ├── domain tag (AI/ML, Embedded, SWE, CS Theory, General)
  ├── novelty score 1–10
  ├── commercial potential 1–10
  ├── 3–5 keyword tags
  └── vector embedding (OpenAI ada-002 or local model)
      │
      ▼ (runs once daily)
[Trend Detector Agent]
  ├── clusters recent embeddings
  ├── identifies emerging topics
  └── flags "hot" trends
      │
      ▼
[Idea Generator Agent]  ← Tree of Thoughts
  ├── reads top-scored articles from last 7 days
  ├── generates 3 startup idea candidates per trend
  ├── self-critiques each idea
  └── stores final ideas with source article links
```

---

## 3. Phase 1 — Docker Environment

**Goal:** All services running locally with one command  
**Estimated time:** 1–2 days  
**Status:** ✅ Already done

### Services to run
| Container | Image | Purpose |
|---|---|---|
| `postgres` | pgvector/pgvector:pg16 | Main database + vector search |
| `redis` | redis:7-alpine | Celery broker + cache |
| `backend` | Custom (python:3.12-slim) | FastAPI API server |
| `celery_worker` | Same as backend | Runs AI agent tasks |
| `celery_beat` | Same as backend | Schedules periodic scraping |
| `flower` | Same as backend | Task monitoring UI |
| `frontend` | Custom (node:20-alpine) | Next.js UI |
| `nginx` | nginx:alpine | Reverse proxy |

### Checklist
- [ ] `docker compose up --build` starts without errors
- [ ] `http://localhost:8000/health` returns `{"status": "ok"}`
- [ ] `http://localhost:5555` shows Flower dashboard
- [ ] PostgreSQL accepts connections
- [ ] Redis accepts connections

---

## 4. Phase 2 — Database & Models

**Goal:** Full schema defined, migrations working, seed data loaded  
**Estimated time:** 2–3 days

### Tables to create

#### `sources`
Stores the 100+ resources to scrape.
```
id, name, url, category, format, feed_url,
scrape_method (rss|html|playwright),
article_selector (CSS selector for HTML/Playwright),
is_active, last_scraped_at, scrape_interval_hours,
created_at
```

#### `articles`
Every scraped article.
```
id, source_id (FK), url (unique), title, content,
summary, author, published_at, scraped_at,
domain, tags[], novelty_score, commercial_potential,
is_classified, embedding (vector 1536),
created_at, updated_at
```

#### `scrape_jobs`
Audit log of every scrape run.
```
id, source_id (FK), status (pending|running|done|failed),
articles_found, articles_new, error_message,
started_at, completed_at, created_at
```

#### `trends`
Detected emerging topics.
```
id, title, description, domain, article_ids[],
heat_score, detected_at, expires_at
```

#### `startup_ideas`
AI-generated startup concepts.
```
id, title, description, problem_solved,
tech_stack[], market_size, difficulty (Low|Medium|High),
time_to_mvp, revenue_model, estimated_cost_to_start,
source_article_ids[], trend_id (FK nullable),
upvotes, is_featured, created_at
```

#### `users` (optional for MVP)
```
id, email, password_hash, created_at, last_login_at
```

### Steps
1. Install Alembic: `pip install alembic`
2. Run `alembic init migrations`
3. Write SQLAlchemy models for each table in `app/models/`
4. Generate migration: `alembic revision --autogenerate -m "initial"`
5. Apply: `alembic upgrade head`
6. Seed sources table with the 100+ resource list

### Checklist
- [ ] All tables created via migration (not raw SQL)
- [ ] pgvector extension enabled
- [ ] All 100+ sources seeded into `sources` table
- [ ] Can query articles with vector similarity search
- [ ] Alembic migration history is clean

---

## 5. Phase 3 — Scraper Pipeline

**Goal:** All 100+ sources scraped automatically on a schedule  
**Estimated time:** 1–2 weeks

### Source configuration system

Each source in the DB gets a `scrape_method` and optionally a `feed_url` or `article_selector`. The scraper reads this config and applies the right strategy automatically — you write the logic once per method, not once per site.

```python
# Three strategies — same interface, different implementation
class RSSStrategy:
    def scrape(self, source) -> list[Article]: ...

class HTMLStrategy:
    def scrape(self, source) -> list[Article]: ...

class PlaywrightStrategy:
    def scrape(self, source) -> list[Article]: ...
```

### RSS scraping (priority — covers ~60% of sources)

Use `feedparser` library. Steps:
1. Fetch the feed URL
2. Parse entries (title, link, published date, summary)
3. For each entry, check if URL already exists in DB
4. If new, save to `articles` table with `is_classified=False`
5. Trigger classifier task for each new article

Sources with RSS feeds to configure first:
- Simon Willison → `https://simonwillison.net/atom/everything/`
- BAIR Blog → `https://bair.berkeley.edu/blog/feed.xml`
- Interrupt (Memfault) → `https://interrupt.memfault.com/feed.xml`
- Quanta Magazine → `https://api.quantamagazine.org/feed/`
- Hacker News → `https://news.ycombinator.com/rss`
- arXiv CS → `https://arxiv.org/rss/cs`
- Ars Technica → `https://feeds.arstechnica.com/arstechnica/index`
- IEEE Spectrum → `https://spectrum.ieee.org/feeds/feed.rss`

### HTML scraping (covers ~30% of sources)

Use `httpx` (async HTTP) + `BeautifulSoup`. Steps:
1. Fetch the page HTML with httpx
2. Parse with BeautifulSoup using the `article_selector` from DB
3. Extract title, URL, date from each matching element
4. Deduplicate against existing articles
5. Save and trigger classifier

### Playwright scraping (covers ~10% of sources)

Use `playwright` async API. Steps:
1. Launch headless Chromium
2. Navigate to the source URL
3. Wait for article elements to appear (`page.wait_for_selector`)
4. Extract content from rendered DOM
5. Same dedup → save → classify flow

### Celery task structure

```python
# Beat triggers this every 6 hours
@celery_app.task
def scrape_all_sources():
    sources = get_active_sources()
    for source in sources:
        scrape_source.delay(source.id)  # fan out

# One task per source, runs in parallel
@celery_app.task
def scrape_source(source_id):
    source = get_source(source_id)
    strategy = get_strategy(source.scrape_method)
    articles = strategy.scrape(source)
    new_articles = save_new_articles(articles)
    for article in new_articles:
        classify_article.delay(article.id)  # trigger classifier
```

### Error handling
- Wrap each scrape in try/except, log to `scrape_jobs` table
- Retry failed tasks up to 3 times with exponential backoff
- If a source fails 5 times in a row, set `is_active=False` and alert
- Rate limit: add 1–2 second delay between requests to same domain

### Checklist
- [ ] RSS scraper working for 10+ sources
- [ ] HTML scraper working for 5+ sources
- [ ] Playwright scraper working for 3+ sources
- [ ] Celery Beat triggers scraping every 6 hours
- [ ] New articles appear in DB within minutes of being published
- [ ] Duplicate articles are never saved twice
- [ ] Failed scrapes are logged with error details
- [ ] Flower dashboard shows tasks executing correctly

---

## 6. Phase 4 — AI Agent Orchestra

**Goal:** Every scraped article gets classified; trends and ideas get generated  
**Estimated time:** 2 weeks

### Agent 1 — Classifier Agent (LangGraph)

**Trigger:** Called for every new article by the scraper  
**Input:** Article title + content (truncated to 2000 chars)  
**Output:** Structured JSON classification

```python
CLASSIFIER_SYSTEM_PROMPT = """
You are a senior technology analyst. Given an article, return a JSON object with:
- domain: one of ["AI/ML", "Software Engineering", "Embedded Systems", "CS Theory", "General Tech"]
- tags: list of 3-5 specific technology keywords (e.g. ["ESP32-P4", "Matter 1.5", "BLE 5.3"])
- novelty_score: integer 1-10 (10 = breakthrough, 1 = routine news)
- commercial_potential: integer 1-10 (10 = clear large market, 1 = purely academic)
- summary: 2-3 sentence plain English summary

Return only valid JSON. No explanation text.
"""
```

Use **Structured Output / JSON mode** to guarantee valid JSON every time.

After classification, generate a vector embedding of the article summary using OpenAI's `text-embedding-ada-002` and store in the `embedding` column.

### Agent 2 — Trend Detector Agent (runs daily)

**Trigger:** Celery Beat, once per day at midnight  
**Input:** All articles from the last 7 days with embeddings  
**Process:**
1. Fetch all embeddings from last 7 days
2. Use cosine similarity to cluster related articles
3. For clusters with 3+ articles, identify the common theme
4. Calculate a "heat score" based on novelty scores + article count
5. Save to `trends` table

```python
# Pseudo-code for clustering
embeddings = fetch_recent_embeddings(days=7)
clusters = cluster_by_similarity(embeddings, threshold=0.85)
for cluster in clusters:
    if len(cluster.articles) >= 3:
        theme = summarize_cluster(cluster)  # LLM call
        save_trend(theme, cluster.article_ids, heat_score)
```

### Agent 3 — Idea Generator Agent (Tree of Thoughts)

**Trigger:** Celery Beat, once per day after Trend Detector  
**Input:** Top 10 trends from the last 7 days  
**Prompting method:** Tree of Thoughts + Self-Critique

**Step 1 — Generate candidates**
```
For each trend, generate 3 startup idea candidates.
Each idea must include:
- Title (catchy, max 5 words)
- Problem it solves (1 sentence)
- Target customer
- Core feature set (3 bullet points)
- Revenue model
- Estimated time to MVP
- Required tech stack
- Difficulty: Low / Medium / High
```

**Step 2 — Self-critique (Constitutional AI)**
```
Review each idea against these criteria:
1. Is the market large enough? (reject if too niche)
2. Can one developer build an MVP in under 3 months?
3. Is there a clear way to charge money?
4. Does it use the technology trend in a non-trivial way?
5. Is it already a saturated market with 10+ established players?

Score each idea 1-10. Keep only ideas scoring 7+.
```

**Step 3 — Save to DB**  
Link each final idea to the source articles that inspired it.

### Prompting patterns used per agent

| Agent | Prompting Method |
|---|---|
| Classifier | Few-Shot + Structured JSON Output + System Persona |
| Trend Detector | Chain of Thought + RAG |
| Idea Generator | Tree of Thoughts + Self-Critique + Prompt Chaining |

### Checklist
- [ ] Classifier correctly tags articles with domain and scores
- [ ] Embeddings stored in pgvector for all classified articles
- [ ] Semantic search returns relevant articles (test with 5 queries)
- [ ] Trend detector identifies at least 3 trends per week
- [ ] Idea generator produces 5–10 ideas per day
- [ ] All ideas link back to source articles
- [ ] Flower shows all three agent tasks running on schedule

---

## 7. Phase 5 — FastAPI Backend

**Goal:** REST API serving all data to the frontend  
**Estimated time:** 1 week

### Endpoints to build

#### Articles
```
GET  /api/articles              # paginated feed, filter by domain/tags
GET  /api/articles/:id          # single article with related articles
GET  /api/articles/search?q=    # semantic search via pgvector
```

#### Sources
```
GET  /api/sources               # list all sources with scrape status
POST /api/sources/:id/scrape    # manually trigger scrape for a source
```

#### Trends
```
GET  /api/trends                # current trending topics
GET  /api/trends/:id            # trend with all related articles
```

#### Ideas
```
GET  /api/ideas                 # paginated startup ideas
GET  /api/ideas/:id             # single idea with source articles
POST /api/ideas/:id/upvote      # upvote an idea
GET  /api/ideas/filter?domain=  # filter by domain/difficulty/time
```

#### Stats (for dashboard)
```
GET  /api/stats                 # articles today, sources active, ideas generated
```

### Semantic search implementation

```python
@router.get("/articles/search")
async def search_articles(q: str, db: AsyncSession = Depends(get_db)):
    # 1. Embed the query
    query_embedding = await get_embedding(q)
    
    # 2. Find similar articles using pgvector cosine similarity
    results = await db.execute(
        """
        SELECT *, 1 - (embedding <=> :embedding) AS similarity
        FROM articles
        WHERE is_classified = true
        ORDER BY embedding <=> :embedding
        LIMIT 20
        """,
        {"embedding": query_embedding}
    )
    return results.fetchall()
```

### Response format
All list endpoints return:
```json
{
  "items": [...],
  "total": 1234,
  "page": 1,
  "page_size": 20,
  "has_next": true
}
```

### Checklist
- [ ] All endpoints return correct data
- [ ] Pagination works on all list endpoints
- [ ] Semantic search returns relevant results
- [ ] `/docs` Swagger UI shows all endpoints with examples
- [ ] Errors return proper HTTP status codes (404, 422, 500)
- [ ] CORS configured for frontend origin

---

## 8. Phase 6 — Next.js Frontend

**Goal:** Clean, fast dashboard for exploring articles and ideas  
**Estimated time:** 2 weeks  
**Stack:** Next.js 14 · Tailwind CSS · shadcn/ui · TanStack Query

### Pages to build

#### `/` — Home / Feed
- Header with SignalForge logo + search bar
- Sidebar: filter by domain (All / AI/ML / Embedded / SWE / CS Theory)
- Main feed: article cards sorted by scraped_at desc
- Each card shows: title, source name, domain tag, novelty score badge, published date
- Infinite scroll or pagination

#### `/trends` — Trending Topics
- Grid of trend cards, each showing:
  - Trend title
  - Heat score (visual bar)
  - Number of related articles
  - Top 3 tags
- Click a trend → opens trend detail page

#### `/ideas` — Startup Ideas
- The most important page for your value proposition
- Filter by: difficulty, time-to-MVP, domain, revenue model
- Each idea card shows:
  - Title + one-line description
  - Difficulty badge (Low/Medium/High) with color
  - Time to MVP (e.g. "6–8 weeks")
  - Revenue model
  - Tech stack chips
  - "Inspired by N articles" link
  - Upvote button
- Click an idea → full detail page with all fields + source articles

#### `/sources` — Sources Dashboard
- Table of all 100+ sources
- Shows: name, category, last scraped, articles count, status
- Manual "scrape now" button per source
- Visual indicator: green (healthy) / red (failing)

#### `/search` — Semantic Search Results
- Shows results for a query with similarity scores
- Groups results by domain

### Component structure
```
components/
├── layout/
│   ├── Header.tsx
│   ├── Sidebar.tsx
│   └── Footer.tsx
├── articles/
│   ├── ArticleCard.tsx
│   ├── ArticleFeed.tsx
│   └── ArticleDetail.tsx
├── ideas/
│   ├── IdeaCard.tsx
│   ├── IdeaFeed.tsx
│   └── IdeaDetail.tsx
├── trends/
│   ├── TrendCard.tsx
│   └── TrendFeed.tsx
└── ui/
    ├── Badge.tsx
    ├── ScoreBar.tsx
    └── SearchBar.tsx
```

### Data fetching
Use **TanStack Query** (React Query) for all API calls:
- Automatic caching and background refetching
- Loading and error states handled cleanly
- Optimistic updates for upvotes

### Checklist
- [ ] Home feed loads and displays articles
- [ ] Domain filter works
- [ ] Trends page shows current trending topics
- [ ] Ideas page shows generated ideas with all fields
- [ ] Semantic search returns and displays results
- [ ] Sources dashboard shows scrape status
- [ ] App is responsive (works on mobile)
- [ ] Loading states shown during API calls
- [ ] Error states handled gracefully

---

## 9. Phase 7 — Startup Idea Generator (Enhanced)

**Goal:** Make the ideas section compelling enough to be the main reason people visit  
**Estimated time:** 1 week

### Enhancements over basic idea generation

#### User-directed idea generation
Add an endpoint and UI where users can input a specific technology or domain and get custom ideas on-demand:

```
POST /api/ideas/generate
Body: { "topic": "ESP32-P4 + edge AI", "constraints": "solo developer, <$10K" }
```

This runs the full Tree of Thoughts pipeline on-demand using RAG to pull relevant recent articles.

#### Idea detail page extras
- **"Build this" checklist** — AI-generated week-by-week plan for the first month
- **Similar ideas** — semantic search over other ideas
- **Market validation questions** — 5 questions to validate before building
- **Competitive landscape** — brief analysis of existing players

#### Weekly digest
Every Monday, generate a "Top 5 Ideas of the Week" summary. Store as a special `featured` flag on ideas. Display prominently on the home page.

### Checklist
- [ ] On-demand idea generation endpoint works
- [ ] User can input a topic and get relevant ideas in <30 seconds
- [ ] Idea detail page shows build checklist
- [ ] Weekly featured ideas surface on homepage
- [ ] Ideas are meaningfully different week to week (not repetitive)

---

## 10. Phase 8 — Polish & Deploy

**Goal:** Production-ready, publicly accessible  
**Estimated time:** 1 week

### Performance
- Add Redis caching for expensive queries (trends, stats, top ideas)
- Add database indexes for all frequently filtered columns
- Paginate all list endpoints, never return unbounded results
- Lazy load images and use Next.js Image component

### Security
- Move all secrets to environment variables (never hardcode)
- Rate limit the API (especially the on-demand idea generation endpoint)
- Validate all inputs with Pydantic
- Add basic API authentication for write endpoints

### Deployment options

**Option A — Railway (recommended for solo dev)**
- Supports Postgres, Redis, Python workers all in one platform
- Deploy backend: connect GitHub repo, Railway auto-detects Python
- Add Postgres and Redis plugins with one click
- Environment variables set in Railway dashboard
- ~$20/month for the full stack

**Option B — Vercel (frontend) + Railway (backend)**
- Frontend on Vercel (best Next.js performance, free tier generous)
- Backend + workers + databases on Railway
- Configure `NEXT_PUBLIC_API_URL` to point to Railway backend URL

### Pre-deploy checklist
- [ ] All secrets in environment variables, none hardcoded
- [ ] `DEBUG=False` in production
- [ ] Database migrations run cleanly on fresh DB
- [ ] Health check endpoint returns 200
- [ ] Frontend builds without errors (`npm run build`)
- [ ] CORS configured for production domain
- [ ] At least 1 week of scraping data in DB before launch

---

## 11. File Structure

```
signalforge/
├── backend/
│   ├── app/
│   │   ├── main.py                    # FastAPI app entry point
│   │   ├── core/
│   │   │   ├── config.py              # Settings via pydantic-settings
│   │   │   ├── database.py            # SQLAlchemy async engine
│   │   │   └── celery_app.py          # Celery config + beat schedule
│   │   ├── models/
│   │   │   ├── article.py             # Article SQLAlchemy model
│   │   │   ├── source.py              # Source model
│   │   │   ├── trend.py               # Trend model
│   │   │   └── idea.py                # StartupIdea model
│   │   ├── api/
│   │   │   ├── articles.py            # /api/articles router
│   │   │   ├── sources.py             # /api/sources router
│   │   │   ├── trends.py              # /api/trends router
│   │   │   └── ideas.py               # /api/ideas router
│   │   ├── agents/
│   │   │   ├── scraper_tasks.py       # Celery scraping tasks
│   │   │   ├── classifier_tasks.py    # Celery classification tasks
│   │   │   ├── trend_tasks.py         # Celery trend detection tasks
│   │   │   └── idea_tasks.py          # Celery idea generation tasks
│   │   ├── scrapers/
│   │   │   ├── base.py                # Abstract base scraper
│   │   │   ├── rss_scraper.py         # feedparser-based
│   │   │   ├── html_scraper.py        # httpx + BeautifulSoup
│   │   │   └── playwright_scraper.py  # Playwright-based
│   │   └── services/
│   │       ├── embedding.py           # Vector embedding service
│   │       └── cache.py               # Redis cache helpers
│   ├── migrations/                    # Alembic migrations
│   ├── tests/
│   ├── init.sql                       # DB init + seed sources
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── app/                           # Next.js 14 app router
│   │   ├── page.tsx                   # Home / feed
│   │   ├── trends/page.tsx
│   │   ├── ideas/page.tsx
│   │   ├── sources/page.tsx
│   │   └── search/page.tsx
│   ├── components/
│   ├── lib/
│   │   └── api.ts                     # API client (fetch wrappers)
│   ├── package.json
│   └── Dockerfile
├── nginx/
│   └── nginx.conf
├── docker-compose.yml
├── .env.example
├── .gitignore
└── README.md
```

---

## 12. Environment Variables

```bash
# Database
POSTGRES_USER=signalforge
POSTGRES_PASSWORD=strong_password_here
POSTGRES_DB=signalforge_db

# Redis
REDIS_PASSWORD=strong_redis_password

# FastAPI
SECRET_KEY=very_long_random_string
DEBUG=True                        # set False in production

# AI Keys (at least one required)
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=sk-ant-...

# Celery
CELERY_BROKER_URL=redis://:${REDIS_PASSWORD}@redis:6379/0
CELERY_RESULT_BACKEND=redis://:${REDIS_PASSWORD}@redis:6379/0

# Scraper
SCRAPE_INTERVAL_HOURS=6
MAX_ARTICLES_PER_SOURCE=50
PLAYWRIGHT_HEADLESS=true

# Frontend
NEXT_PUBLIC_API_URL=http://localhost:8000
NEXT_PUBLIC_APP_NAME=SignalForge
```

---

## 13. Definition of Done

The project is complete and ready to share/monetize when:

- [ ] 100+ sources are being scraped automatically every 6 hours
- [ ] Every article is classified within 5 minutes of being scraped
- [ ] At least 5 new startup ideas are generated every day
- [ ] Semantic search returns relevant results for any tech query
- [ ] The UI is clean, fast, and mobile-friendly
- [ ] The site has been running stably for at least 1 week
- [ ] Deployed to a public URL
- [ ] No API keys or passwords are in the codebase

---

## Build Order Summary

```
Week 1   → Phase 1 (Docker) ✅ + Phase 2 (Database)
Week 2   → Phase 3 (Scraper — RSS first, then HTML, then Playwright)
Week 3   → Phase 3 (finish scrapers) + Phase 4 (Classifier agent)
Week 4   → Phase 4 (Trend detector + Idea generator)
Week 5   → Phase 5 (FastAPI endpoints)
Week 6   → Phase 6 (Next.js frontend — pages + components)
Week 7   → Phase 6 (finish frontend) + Phase 7 (enhanced ideas)
Week 8   → Phase 8 (polish, performance, deploy)
```

> **Rule:** Never move to the next phase until the current phase's checklist is fully done. It's tempting to skip ahead to the fun parts — don't. A solid database and scraper foundation makes everything else easier.
