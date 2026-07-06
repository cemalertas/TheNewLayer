"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { getTrend, getTrendArticles, timeAgo } from "@/lib/api";
import { ArticleCard } from "@/components/articles/ArticleCard";
import { DomainBadge } from "@/components/ui/Badge";
import { Empty, ErrorState, Loading } from "@/components/ui/States";

export function TrendDetail({ id }: { id: string }) {
  const trend = useQuery({
    queryKey: ["trend", id],
    queryFn: () => getTrend(id),
  });
  const articles = useQuery({
    queryKey: ["trend-articles", id],
    queryFn: () => getTrendArticles(id),
  });

  if (trend.isPending) return <Loading label="Loading trend…" />;
  if (trend.isError) return <ErrorState error={trend.error} />;

  const t = trend.data;
  return (
    <div>
      <Link
        href="/trends"
        className="text-sm text-neutral-500 dark:text-neutral-400 underline-offset-2 hover:text-black dark:hover:text-white hover:underline"
      >
        ← All trends
      </Link>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <DomainBadge domain={t.domain} />
        <span className="text-[13px] text-neutral-500 dark:text-neutral-400">
          detected {timeAgo(t.detected_at)} · 🔥 {t.heat_score.toFixed(1)}
        </span>
      </div>
      <h1 className="font-display mt-2 text-4xl font-bold leading-tight text-balance text-black dark:text-white">
        {t.title}
      </h1>
      {t.description && (
        <p className="mt-3 max-w-3xl text-[17px] leading-relaxed text-neutral-600 dark:text-neutral-300">
          {t.description}
        </p>
      )}

      <h2 className="font-display mb-4 mt-10 text-2xl font-bold text-black dark:text-white">
        Articles behind this trend
      </h2>
      {articles.isPending && <Loading />}
      {articles.isError && <ErrorState error={articles.error} />}
      {articles.data &&
        (articles.data.length === 0 ? (
          <Empty message="No linked articles found." />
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
