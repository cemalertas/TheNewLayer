"use client";

import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { searchArticles } from "@/lib/api";
import { ArticleCard } from "@/components/articles/ArticleCard";
import { Pagination } from "@/components/ui/Pagination";
import { Empty, ErrorState, Loading } from "@/components/ui/States";

export default function SearchPage() {
  return (
    <Suspense fallback={<Loading label="Loading search…" />}>
      <SearchResults />
    </Suspense>
  );
}

function SearchResults() {
  const params = useSearchParams();
  const q = (params.get("q") ?? "").trim();
  const [page, setPage] = useState(1);

  const results = useQuery({
    queryKey: ["search", q, page],
    queryFn: () => searchArticles(q, page),
    enabled: q.length >= 2,
  });

  if (q.length < 2) {
    return (
      <Empty message="Type a query in the search bar above — semantic search finds related articles even without exact keyword matches." />
    );
  }

  return (
    <div>
      <h1 className="font-display mb-1 text-3xl font-bold text-black dark:text-white">
        Results for <span className="italic">“{q}”</span>
      </h1>
      <p className="mb-6 text-[15px] text-neutral-500 dark:text-neutral-400">
        Ranked by semantic similarity (falls back to keyword match until
        articles are embedded).
      </p>

      {results.isPending && <Loading label="Searching…" />}
      {results.isError && <ErrorState error={results.error} />}
      {results.data &&
        (results.data.items.length === 0 ? (
          <Empty message="No matches — try different terms." />
        ) : (
          <>
            <div className="grid gap-x-8 gap-y-8 md:grid-cols-2">
              {results.data.items.map((a) => (
                <ArticleCard key={a.id} article={a} />
              ))}
            </div>
            <Pagination
              page={page}
              hasNext={results.data.has_next}
              total={results.data.total}
              onChange={setPage}
            />
          </>
        ))}
    </div>
  );
}
