"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { getIdea, getIdeaArticles, getTrend, timeAgo } from "@/lib/api";
import { buildIdeaPrompt, downloadMarkdown } from "@/lib/ideaPrompt";
import { ArticleCard } from "@/components/articles/ArticleCard";
import { DifficultyBadge, TagChip } from "@/components/ui/Badge";
import { Empty, ErrorState, Loading } from "@/components/ui/States";

export function IdeaDetail({ id }: { id: string }) {
  const idea = useQuery({ queryKey: ["idea", id], queryFn: () => getIdea(id) });
  const articles = useQuery({
    queryKey: ["idea-articles", id],
    queryFn: () => getIdeaArticles(id),
  });
  const trendId = idea.data?.trend_id ?? null;
  const trend = useQuery({
    queryKey: ["trend", trendId],
    queryFn: () => getTrend(trendId!),
    enabled: !!trendId,
  });
  const [copied, setCopied] = useState(false);

  function makePrompt() {
    return buildIdeaPrompt(
      idea.data!,
      trend.data ?? null,
      articles.data ?? [],
    );
  }

  async function copyPrompt() {
    await navigator.clipboard.writeText(makePrompt());
    setCopied(true);
    setTimeout(() => setCopied(false), 2500);
  }

  if (idea.isPending) return <Loading label="Loading idea…" />;
  if (idea.isError) return <ErrorState error={idea.error} />;

  const i = idea.data;
  const facts: [string, string | null][] = [
    ["Problem solved", i.problem_solved],
    ["Revenue model", i.revenue_model],
    ["Market size", i.market_size],
    ["Time to MVP", i.time_to_mvp],
    ["Cost to start", i.estimated_cost_to_start],
  ];

  return (
    <div>
      <Link
        href="/ideas"
        className="text-sm text-neutral-500 dark:text-neutral-400 underline-offset-2 hover:text-black dark:hover:text-white hover:underline"
      >
        ← All ideas
      </Link>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        {i.is_featured && (
          <span className="rounded-full bg-black dark:bg-white px-2.5 py-0.5 text-xs font-medium text-white dark:text-black">
            ★ Featured
          </span>
        )}
        <DifficultyBadge difficulty={i.difficulty} />
        <span className="text-[13px] text-neutral-500 dark:text-neutral-400">
          ▲ {i.upvotes} · generated {timeAgo(i.created_at)}
        </span>
      </div>

      <h1 className="font-display mt-2 text-4xl font-bold leading-tight text-balance text-black dark:text-white">
        {i.title}
      </h1>
      <p className="mt-3 max-w-3xl text-[17px] leading-relaxed text-neutral-700 dark:text-neutral-300">
        {i.description}
      </p>

      {/* ── Deep-dive export ─────────────────────────────────── */}
      <div className="mt-5 flex flex-wrap items-center gap-2">
        <button
          onClick={copyPrompt}
          className="rounded-full bg-black dark:bg-white px-5 py-2 text-[15px] font-medium text-white dark:text-black transition-colors hover:bg-neutral-700 dark:hover:bg-neutral-300"
        >
          {copied ? "Copied ✓" : "Copy deep-dive prompt"}
        </button>
        <button
          onClick={() =>
            downloadMarkdown(
              `idea-${i.title.toLowerCase().replace(/[^a-z0-9]+/g, "-")}.md`,
              makePrompt(),
            )
          }
          className="rounded-full border border-neutral-300 dark:border-neutral-700 px-5 py-2 text-[15px] text-neutral-700 dark:text-neutral-300 transition-colors hover:border-black dark:hover:border-white hover:text-black dark:hover:text-white"
        >
          Download .md
        </button>
        <span className="text-sm text-neutral-500 dark:text-neutral-400">
          Paste into Claude / ChatGPT to turn this draft into a real plan —
          includes the trend and its source articles.
        </span>
      </div>

      <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {facts
          .filter(([, value]) => value)
          .map(([label, value]) => (
            <div key={label} className="border-t-4 border-black dark:border-white pt-2">
              <div className="text-xs font-bold uppercase tracking-wider text-neutral-500 dark:text-neutral-400">
                {label}
              </div>
              <div className="mt-1 text-[15px] text-neutral-800 dark:text-neutral-200">{value}</div>
            </div>
          ))}
      </div>

      {(i.tech_stack?.length ?? 0) > 0 && (
        <div className="mt-8">
          <h2 className="mb-2 text-sm font-bold uppercase tracking-wider text-neutral-500 dark:text-neutral-400">
            Suggested tech stack
          </h2>
          <div className="flex flex-wrap gap-1.5">
            {i.tech_stack!.map((tech) => (
              <TagChip key={tech} tag={tech} />
            ))}
          </div>
        </div>
      )}

      <h2 className="font-display mb-4 mt-10 text-2xl font-bold text-black dark:text-white">
        Source articles that inspired this idea
      </h2>
      {articles.isPending && <Loading />}
      {articles.isError && <ErrorState error={articles.error} />}
      {articles.data &&
        (articles.data.length === 0 ? (
          <Empty message="No linked source articles." />
        ) : (
          <div className="grid gap-x-8 gap-y-8 md:grid-cols-2">
            {articles.data.map((a) => (
              <ArticleCard key={a.id} article={a} />
            ))}
          </div>
        ))}
    </div>
  );
}
