"""Celery application — broker config + beat schedule.

Workers import this module to discover tasks:
    celery -A app.core.celery_app worker --loglevel=info

Beat uses the same module for periodic scheduling:
    celery -A app.core.celery_app beat --loglevel=info
"""

from celery import Celery
from celery.schedules import crontab

from app.core.config import settings


broker_url = settings.celery_broker_url or settings.redis_url
result_backend = settings.celery_result_backend or settings.redis_url

# ── Create the Celery instance ─────────────────
celery_app = Celery(
    "theNewLayer",
    broker=broker_url,
    backend=result_backend,
    # Explicit includes: autodiscover_tasks() only finds modules literally
    # named "tasks", so our *_tasks modules must be listed here.
    include=[
        "app.agents.scraper_tasks",
        "app.agents.classifier_tasks",
        "app.agents.trend_tasks",
        "app.agents.idea_tasks",
    ],
)

# ── Serialisation & general settings ───────────
celery_app.conf.update(
    # JSON everywhere — safe, debuggable, no pickle footguns
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,

    # ── Reliability ────────────────────────────
    task_acks_late=True,                  # ack after execution, not before
    worker_prefetch_multiplier=1,         # one task at a time per worker process
    task_reject_on_worker_lost=True,      # re-queue if worker crashes mid-task

    # ── Result expiry ──────────────────────────
    result_expires=60 * 60 * 24,          # 24 hours

    # ── Retry defaults ─────────────────────────
    task_default_retry_delay=60,          # 1 min first retry
    task_max_retries=3,

    # ── Rate limiting (be polite to scraped sites)
    worker_concurrency=4,                 # max parallel tasks per worker
)

# ── Beat schedule ──────────────────────────────
celery_app.conf.beat_schedule = {
    # Scrape all active sources every N hours (default 6)
    "scrape-all-sources": {
        "task": "app.agents.scraper_tasks.scrape_all_sources",
        "schedule": 60 * 60 * settings.scrape_interval_hours,  # seconds
        "options": {"queue": "scraping"},
    },

    # Backfill classification hourly (catches articles scraped while the
    # LLM key was missing, plus any classify tasks that were dropped)
    "classify-backfill-hourly": {
        "task": "app.agents.classifier_tasks.classify_pending_articles",
        "schedule": crontab(minute=15),
        "options": {"queue": "ai"},
    },

    # Detect trends once per day at 00:30 UTC
    "detect-trends-daily": {
        "task": "app.agents.trend_tasks.detect_trends",
        "schedule": crontab(hour=0, minute=30),
        "options": {"queue": "ai"},
    },

    # Generate startup ideas once per day at 01:00 UTC
    # (runs after trend detector so it can use fresh trends)
    "generate-ideas-daily": {
        "task": "app.agents.idea_tasks.generate_ideas",
        "schedule": crontab(hour=1, minute=0),
        "options": {"queue": "ai"},
    },

    # Weekly featured ideas — every Monday at 06:00 UTC
    "weekly-featured-ideas": {
        "task": "app.agents.idea_tasks.select_weekly_featured",
        "schedule": crontab(hour=6, minute=0, day_of_week="monday"),
        "options": {"queue": "ai"},
    },
}

# ── Route tasks to queues ──────────────────────
celery_app.conf.task_routes = {
    "app.agents.scraper_tasks.*": {"queue": "scraping"},
    "app.agents.classifier_tasks.*": {"queue": "ai"},
    "app.agents.trend_tasks.*": {"queue": "ai"},
    "app.agents.idea_tasks.*": {"queue": "ai"},
}