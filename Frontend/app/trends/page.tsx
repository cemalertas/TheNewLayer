"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { detectTrendsNow, getTrends } from "@/lib/api";
import { TrendCard } from "@/components/trends/TrendCard";
import { Pagination } from "@/components/ui/Pagination";
import { Empty, ErrorState, Loading } from "@/components/ui/States";

export default function TrendsPage() {
  const [page, setPage] = useState(1);
  const queryClient = useQueryClient();
  const trends = useQuery({
    queryKey: ["trends", page],
    queryFn: () => getTrends(page),
  });

  const detect = useMutation({
    mutationFn: detectTrendsNow,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["trends"] }),
  });

  const maxHeat = Math.max(
    1,
    ...(trends.data?.items.map((t) => t.heat_score) ?? []),
  );

  return (
    <div>
      <div className="mb-1 flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-display text-3xl font-bold text-black dark:text-white">
          Trending topics
        </h1>
        <button
          onClick={() => detect.mutate()}
          disabled={detect.isPending}
          className="rounded-full bg-black dark:bg-white px-5 py-2 text-[15px] font-medium text-white dark:text-black transition-colors hover:bg-neutral-700 dark:hover:bg-neutral-300 disabled:opacity-40"
        >
          {detect.isPending ? "Detecting… (~1 min)" : "Detect now"}
        </button>
      </div>
      <p className="mb-2 text-[15px] text-neutral-500 dark:text-neutral-400">
        Emerging themes detected daily by clustering related articles.
      </p>
      {detect.isError && (
        <p className="mb-3 text-sm text-rose-600 dark:text-rose-400">
          {detect.error instanceof Error
            ? detect.error.message
            : "Detection failed"}
        </p>
      )}
      {detect.isSuccess && (
        <p className="mb-3 text-sm text-emerald-700 dark:text-emerald-400">
          Scanned {detect.data.articles ?? 0} articles —{" "}
          {detect.data.trends ?? 0} new trend(s), {detect.data.refreshed ?? 0}{" "}
          refreshed.
        </p>
      )}
      <div className="mb-6" />

      {trends.isPending && <Loading label="Loading trends…" />}
      {trends.isError && <ErrorState error={trends.error} />}
      {trends.data &&
        (trends.data.items.length === 0 ? (
          <Empty message="No trends detected yet — they appear after articles are classified and the daily trend detector runs." />
        ) : (
          <>
            <div className="grid gap-x-8 gap-y-6 sm:grid-cols-2 lg:grid-cols-3">
              {trends.data.items.map((t) => (
                <TrendCard key={t.id} trend={t} maxHeat={maxHeat} />
              ))}
            </div>
            <Pagination
              page={page}
              hasNext={trends.data.has_next}
              total={trends.data.total}
              onChange={setPage}
            />
          </>
        ))}
    </div>
  );
}
