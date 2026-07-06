import Link from "next/link";
import { timeAgo } from "@/lib/api";
import type { Trend } from "@/lib/types";
import { DomainBadge } from "@/components/ui/Badge";

export function TrendCard({ trend, maxHeat }: { trend: Trend; maxHeat: number }) {
  const pct = maxHeat > 0 ? Math.round((trend.heat_score / maxHeat) * 100) : 0;
  const articleCount = trend.article_ids?.length ?? 0;

  return (
    <Link
      href={`/trends/${trend.id}`}
      className="group block border-b border-neutral-200 dark:border-neutral-800 pb-6"
    >
      <div className="flex items-center gap-2 text-[13px] text-neutral-500 dark:text-neutral-400">
        <DomainBadge domain={trend.domain} />
        <span>{timeAgo(trend.detected_at)}</span>
      </div>

      <h3 className="font-display mt-2.5 text-xl font-bold leading-snug text-black dark:text-white group-hover:underline">
        {trend.title}
      </h3>

      {trend.description && (
        <p className="mt-2 line-clamp-3 text-[15px] leading-relaxed text-neutral-600 dark:text-neutral-300">
          {trend.description}
        </p>
      )}

      <div className="mt-4 flex items-center gap-3 text-sm text-neutral-500 dark:text-neutral-400">
        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-neutral-200 dark:bg-neutral-700">
          <div
            className="h-full bg-gradient-to-r from-amber-400 to-rose-500"
            style={{ width: `${pct}%` }}
          />
        </div>
        <span className="tabular-nums">🔥 {trend.heat_score.toFixed(1)}</span>
        <span>· {articleCount} articles</span>
      </div>
    </Link>
  );
}
