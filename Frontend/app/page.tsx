"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { getArticles, getSources, getStats, getTrends } from "@/lib/api";
import { DOMAINS } from "@/lib/types";
import { ArticleCard, HeroArticleCard } from "@/components/articles/ArticleCard";
import { Pagination } from "@/components/ui/Pagination";
import { Empty, ErrorState, FeedSkeleton } from "@/components/ui/States";

export default function FeedPage() {
  const router = useRouter();
  const [domain, setDomain] = useState<string>("");
  const [sourceId, setSourceId] = useState<string>("");
  const [page, setPage] = useState(1);
  const [combineMode, setCombineMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());

  const articles = useQuery({
    queryKey: ["articles", { domain, sourceId, page }],
    queryFn: () =>
      getArticles({
        page,
        domain: domain || undefined,
        source_id: sourceId || undefined,
      }),
  });
  const stats = useQuery({ queryKey: ["stats"], queryFn: getStats });
  const trends = useQuery({ queryKey: ["trends", 1], queryFn: () => getTrends(1) });
  const sources = useQuery({
    queryKey: ["sources-all"],
    queryFn: () => getSources({ page_size: 200 }),
    staleTime: 5 * 60_000,
  });

  // Group the source picker by category, active sources only
  const sourceGroups = useMemo(() => {
    const groups = new Map<string, { id: string; name: string }[]>();
    for (const s of sources.data?.items ?? []) {
      if (!s.is_active) continue;
      const list = groups.get(s.category) ?? [];
      list.push({ id: s.id, name: s.name });
      groups.set(s.category, list);
    }
    return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [sources.data]);

  function pickDomain(next: string) {
    setDomain(next);
    setPage(1);
  }

  const items = articles.data?.items ?? [];
  // No hero while selecting — every story needs its checkbox
  const showHero = page === 1 && items.length > 0 && !combineMode;
  const rest = showHero ? items.slice(1) : items;

  function toggleSelect(id: string) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  return (
    <div>
      {/* ── Filter toolbar: chips grow (flex-1), controls stay compact
             on the same row; wrapping only when space truly runs out ── */}
      <div className="-mx-4 mb-8 border-b border-neutral-200 dark:border-neutral-800 px-4 pb-4">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
            {["", ...DOMAINS].map((d) => (
              <button
                key={d || "all"}
                onClick={() => pickDomain(d)}
                className={`inline-flex h-9 items-center whitespace-nowrap rounded-full px-4 text-sm font-medium leading-none transition-colors ${
                  domain === d
                    ? "bg-black dark:bg-white text-white dark:text-black"
                    : "border border-neutral-300 dark:border-neutral-700 text-neutral-600 dark:text-neutral-300 hover:border-black dark:hover:border-white hover:text-black dark:hover:text-white"
                }`}
              >
                {d || "All stories"}
              </button>
            ))}
          </div>

          <div className="ml-auto flex shrink-0 items-center gap-2">
            <select
              value={sourceId}
              onChange={(e) => {
                setSourceId(e.target.value);
                setPage(1);
              }}
              className="h-9 w-36 truncate rounded-full border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-900 px-3 text-sm leading-none text-neutral-700 dark:text-neutral-300 focus:border-black dark:focus:border-white focus:outline-none"
              title="Filter by source"
            >
              <option value="">All sources</option>
              {sourceGroups.map(([category, list]) => (
                <optgroup key={category} label={category}>
                  {list.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>

            <button
              onClick={() => {
                setCombineMode(!combineMode);
                setSelectedIds(new Set());
              }}
              className={`inline-flex h-9 items-center whitespace-nowrap rounded-full px-4 text-sm font-medium leading-none transition-colors ${
                combineMode
                  ? "bg-black dark:bg-white text-white dark:text-black"
                  : "border border-neutral-300 dark:border-neutral-700 text-neutral-600 dark:text-neutral-300 hover:border-black dark:hover:border-white hover:text-black dark:hover:text-white"
              }`}
            >
              {combineMode ? "Cancel" : "Combine stories"}
            </button>
          </div>
        </div>
      </div>

      {/* ── Combine selection bar ───────────────────────────── */}
      {combineMode && (
        <div className="mb-8 flex flex-wrap items-center gap-3 border-l-4 border-black dark:border-white bg-neutral-50 dark:bg-neutral-900 p-4">
          <span className="text-[15px] text-neutral-700 dark:text-neutral-300">
            {selectedIds.size < 2
              ? `Tick 2+ stories to combine (${selectedIds.size} selected)`
              : `${selectedIds.size} stories selected`}
          </span>
          <button
            disabled={selectedIds.size < 2}
            onClick={() =>
              router.push(`/combine?ids=${[...selectedIds].join(",")}`)
            }
            className="inline-flex h-9 items-center rounded-full bg-black dark:bg-white px-5 text-sm font-medium leading-none text-white dark:text-black transition-colors hover:bg-neutral-700 dark:hover:bg-neutral-300 disabled:opacity-40"
          >
            Combine {selectedIds.size >= 2 ? selectedIds.size : ""} stories →
          </button>
        </div>
      )}

      <div className="flex flex-col gap-10 lg:flex-row">
        {/* ── Main column ────────────────────────────────────── */}
        <section className="min-w-0 flex-1">
          {articles.isPending && <FeedSkeleton />}
          {articles.isError && <ErrorState error={articles.error} />}
          {articles.data &&
            (items.length === 0 ? (
              <Empty message="Nothing here — most articles are still awaiting AI classification, or this source hasn't been scraped yet." />
            ) : (
              <>
                {showHero && (
                  <div className="mb-8">
                    <HeroArticleCard article={items[0]} />
                  </div>
                )}
                <div className="grid gap-x-8 gap-y-8 md:grid-cols-2">
                  {rest.map((a) => (
                    <ArticleCard
                      key={a.id}
                      article={a}
                      selectable={combineMode}
                      selected={selectedIds.has(a.id)}
                      onToggleSelect={toggleSelect}
                    />
                  ))}
                </div>
                <Pagination
                  page={page}
                  hasNext={articles.data.has_next}
                  total={articles.data.total}
                  onChange={setPage}
                />
              </>
            ))}
        </section>

        {/* ── Right rail ─────────────────────────────────────── */}
        <aside className="shrink-0 space-y-8 lg:w-72">
          {stats.data && (
            <div className="border-t-4 border-black dark:border-white pt-3">
              <h2 className="text-xs font-bold uppercase tracking-[0.2em] text-black dark:text-white">
                Newsroom pulse
              </h2>
              <dl className="mt-4 space-y-3 text-[15px]">
                <div className="flex items-baseline justify-between">
                  <dt className="text-neutral-500 dark:text-neutral-400">Stories today</dt>
                  <dd className="font-display text-2xl font-bold text-black dark:text-white tabular-nums">
                    {stats.data.articles_today}
                  </dd>
                </div>
                <div className="flex items-baseline justify-between">
                  <dt className="text-neutral-500 dark:text-neutral-400">Total archive</dt>
                  <dd className="tabular-nums text-neutral-800 dark:text-neutral-200">
                    {stats.data.articles_total.toLocaleString()}
                  </dd>
                </div>
                <div className="flex items-baseline justify-between">
                  <dt className="text-neutral-500 dark:text-neutral-400">Active sources</dt>
                  <dd className="tabular-nums text-neutral-800 dark:text-neutral-200">
                    {stats.data.sources_active}
                  </dd>
                </div>
                <div className="flex items-baseline justify-between">
                  <dt className="text-neutral-500 dark:text-neutral-400">Awaiting AI review</dt>
                  <dd className="tabular-nums text-neutral-800 dark:text-neutral-200">
                    {stats.data.articles_unclassified.toLocaleString()}
                  </dd>
                </div>
              </dl>
            </div>
          )}

          {(trends.data?.items.length ?? 0) > 0 && (
            <div className="border-t-4 border-black dark:border-white pt-3">
              <h2 className="text-xs font-bold uppercase tracking-[0.2em] text-black dark:text-white">
                Trending now
              </h2>
              <ol className="mt-4 space-y-4">
                {trends.data!.items.slice(0, 5).map((t, i) => (
                  <li key={t.id} className="flex gap-3">
                    <span className="font-display text-2xl font-bold text-neutral-200 dark:text-neutral-700 tabular-nums">
                      {i + 1}
                    </span>
                    <Link
                      href={`/trends/${t.id}`}
                      className="font-display text-[17px] font-medium leading-snug text-neutral-800 dark:text-neutral-200 transition-colors hover:text-black dark:hover:text-white hover:underline"
                    >
                      {t.title}
                    </Link>
                  </li>
                ))}
              </ol>
              <Link
                href="/trends"
                className="mt-4 inline-block text-sm font-medium text-neutral-500 dark:text-neutral-400 underline-offset-2 hover:text-black dark:hover:text-white hover:underline"
              >
                All trends →
              </Link>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
