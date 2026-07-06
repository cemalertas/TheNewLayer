"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { getSources, timeAgo, triggerScrape } from "@/lib/api";
import { Badge } from "@/components/ui/Badge";
import { Pagination } from "@/components/ui/Pagination";
import { Empty, ErrorState, Loading } from "@/components/ui/States";

const METHOD_COLORS: Record<string, string> = {
  rss: "bg-emerald-100 text-emerald-700 border-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-500/30",
  html: "bg-sky-100 text-sky-700 border-sky-200 dark:bg-sky-500/15 dark:text-sky-300 dark:border-sky-500/30",
  playwright:
    "bg-violet-100 text-violet-700 border-violet-200 dark:bg-violet-500/15 dark:text-violet-300 dark:border-violet-500/30",
};

export default function SourcesPage() {
  const [page, setPage] = useState(1);
  const sources = useQuery({
    queryKey: ["sources", page],
    queryFn: () => getSources({ page, page_size: 50 }),
  });

  return (
    <div>
      <h1 className="font-display mb-1 text-3xl font-bold text-black dark:text-white">
        Sources
      </h1>
      <p className="mb-6 text-[15px] text-neutral-500 dark:text-neutral-400">
        Everything being scraped, how, and when it last ran.
      </p>

      {sources.isPending && <Loading label="Loading sources…" />}
      {sources.isError && <ErrorState error={sources.error} />}
      {sources.data &&
        (sources.data.items.length === 0 ? (
          <Empty message="No sources — the backend seeds them on first startup." />
        ) : (
          <>
            <div className="overflow-x-auto rounded-md border border-neutral-200 dark:border-neutral-800">
              <table className="w-full min-w-160 text-[15px]">
                <thead>
                  <tr className="border-b-2 border-black dark:border-white bg-neutral-50 dark:bg-neutral-900 text-left text-xs font-bold uppercase tracking-wider text-neutral-600 dark:text-neutral-300">
                    <th className="px-3 py-3">Source</th>
                    <th className="px-3 py-3">Category</th>
                    <th className="px-3 py-3">Method</th>
                    <th className="px-3 py-3">Last scraped</th>
                    <th className="px-3 py-3">Status</th>
                    <th className="px-3 py-3"></th>
                  </tr>
                </thead>
                <tbody>
                  {sources.data.items.map((s) => (
                    <tr
                      key={s.id}
                      className="border-b border-neutral-100 dark:border-neutral-800 last:border-0 hover:bg-neutral-50 dark:hover:bg-neutral-900"
                    >
                      <td className="px-3 py-3">
                        <a
                          href={s.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="font-medium text-black dark:text-white underline-offset-2 hover:underline"
                        >
                          {s.name}
                        </a>
                      </td>
                      <td className="px-3 py-3 text-neutral-600 dark:text-neutral-300">{s.category}</td>
                      <td className="px-3 py-3">
                        <Badge
                          className={
                            METHOD_COLORS[s.scrape_method] ?? METHOD_COLORS.rss
                          }
                        >
                          {s.scrape_method}
                        </Badge>
                      </td>
                      <td className="px-3 py-3 text-neutral-500 dark:text-neutral-400">
                        {timeAgo(s.last_scraped_at)}
                      </td>
                      <td className="px-3 py-3">
                        <span
                          className={`inline-block size-2.5 rounded-full ${
                            s.is_active ? "bg-emerald-500" : "bg-rose-500"
                          }`}
                          title={s.is_active ? "active" : "deactivated (failing)"}
                        />
                      </td>
                      <td className="px-3 py-3 text-right">
                        <ScrapeButton sourceId={s.id} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              page={page}
              hasNext={sources.data.has_next}
              total={sources.data.total}
              onChange={setPage}
            />
          </>
        ))}
    </div>
  );
}

function ScrapeButton({ sourceId }: { sourceId: string }) {
  const scrape = useMutation({ mutationFn: () => triggerScrape(sourceId) });
  return (
    <button
      onClick={() => scrape.mutate()}
      disabled={scrape.isPending || scrape.isSuccess}
      className="rounded-full border border-neutral-300 dark:border-neutral-700 px-3 py-1 text-sm text-neutral-600 dark:text-neutral-300 transition-colors hover:border-black dark:hover:border-white hover:text-black dark:hover:text-white disabled:opacity-40"
    >
      {scrape.isSuccess ? "Queued ✓" : scrape.isPending ? "…" : "Scrape now"}
    </button>
  );
}
