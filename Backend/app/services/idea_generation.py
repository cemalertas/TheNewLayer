"""
Startup idea generation pipeline (spec.md §6 Agent 3, §9 on-demand).

Two LLM passes (Tree of Thoughts + Self-Critique):
    1. generate 3 idea candidates for a context
    2. skeptical critique scores each 1-10; only ideas scoring >= 7 survive

Used by the daily idea_tasks and by POST /api/ideas/generate.
"""

import logging

from app.agents.prompts import (
    IDEA_CRITIQUE_SYSTEM_PROMPT,
    IDEA_GENERATION_SYSTEM_PROMPT,
)
from app.services.llm import complete_json

logger = logging.getLogger(__name__)

MIN_KEEP_SCORE = 7
VALID_DIFFICULTIES = {"Low", "Medium", "High"}


def validate_idea(data: dict) -> dict | None:
    """Normalise one raw candidate into StartupIdea column values (pure)."""
    if not isinstance(data, dict):
        return None

    title = str(data.get("title") or "").strip()[:255]
    description = str(data.get("description") or "").strip()
    if not title or not description:
        return None

    difficulty = str(data.get("difficulty") or "").strip().capitalize()
    if difficulty not in VALID_DIFFICULTIES:
        difficulty = None

    tech_stack = data.get("tech_stack") or []
    if not isinstance(tech_stack, list):
        tech_stack = []
    tech_stack = [str(t).strip()[:80] for t in tech_stack if str(t).strip()][:6]

    def text_field(key: str, limit: int) -> str | None:
        value = str(data.get(key) or "").strip()
        return value[:limit] or None

    return {
        "title": title,
        "description": description,
        "problem_solved": text_field("problem_solved", 2000),
        "tech_stack": tech_stack,
        "market_size": text_field("market_size", 100),
        "difficulty": difficulty,
        "time_to_mvp": text_field("time_to_mvp", 50),
        "revenue_model": text_field("revenue_model", 2000),
        "estimated_cost_to_start": text_field("estimated_cost_to_start", 100),
    }


def filter_by_scores(
    ideas: list[dict], scores: list, min_score: int = MIN_KEEP_SCORE
) -> list[dict]:
    """Keep ideas whose critique score clears the bar (pure).

    Score entries may be ints or {"score": n, ...} dicts; a missing or
    unparseable score rejects the idea (be conservative)."""
    kept = []
    for idx, idea in enumerate(ideas):
        raw = scores[idx] if idx < len(scores) else None
        if isinstance(raw, dict):
            raw = raw.get("score")
        try:
            score = int(raw)
        except (TypeError, ValueError):
            continue
        if score >= min_score:
            kept.append(idea)
    return kept


async def generate_ideas_for_context(context: str) -> list[dict]:
    """Run the generate → critique pipeline. Returns validated survivors."""
    raw = await complete_json(IDEA_GENERATION_SYSTEM_PROMPT, context, max_tokens=3000)
    candidates_raw = raw.get("ideas", []) if isinstance(raw, dict) else raw
    candidates = [
        idea for idea in map(validate_idea, candidates_raw) if idea is not None
    ]
    if not candidates:
        return []

    import json

    critique = await complete_json(
        IDEA_CRITIQUE_SYSTEM_PROMPT,
        json.dumps(candidates, ensure_ascii=False),
        max_tokens=1500,
    )
    scores = critique.get("scores", []) if isinstance(critique, dict) else critique

    survivors = filter_by_scores(candidates, scores)
    logger.info(
        f"idea generation: {len(candidates)} candidates → {len(survivors)} kept"
    )
    return survivors
