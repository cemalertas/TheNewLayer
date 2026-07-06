"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { generateIdeas, getIdeas, runIdeasDaily } from "@/lib/api";
import { IdeaCard } from "@/components/ideas/IdeaCard";
import { Pagination } from "@/components/ui/Pagination";
import { Empty, ErrorState, Loading } from "@/components/ui/States";

const DIFFICULTIES = ["", "Low", "Medium", "High"] as const;

export default function IdeasPage() {
  const [page, setPage] = useState(1);
  const [difficulty, setDifficulty] = useState("");
  const [sort, setSort] = useState<"newest" | "upvotes">("newest");
  const [featuredOnly, setFeaturedOnly] = useState(false);

  const ideas = useQuery({
    queryKey: ["ideas", { page, difficulty, sort, featuredOnly }],
    queryFn: () =>
      getIdeas({
        page,
        difficulty: difficulty || undefined,
        sort,
        featured_only: featuredOnly || undefined,
      }),
  });

  return (
    <div>
      <div className="mb-1 flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-display text-3xl font-bold text-black dark:text-white">
          Startup ideas
        </h1>
        <RunDailyButton />
      </div>
      <p className="mb-5 text-[15px] text-neutral-500 dark:text-neutral-400">
        AI-generated concepts grounded in current articles — each idea links
        back to its sources.
      </p>

      <GenerateForm />

      {/* ── Filters ─────────────────────────────────────────── */}
      <div className="mb-6 flex flex-wrap items-center gap-2 text-[15px]">
        {DIFFICULTIES.map((d) => (
          <button
            key={d || "all"}
            onClick={() => {
              setDifficulty(d);
              setPage(1);
            }}
            className={`rounded-full px-4 py-1.5 transition-colors ${
              difficulty === d
                ? "bg-black dark:bg-white text-white dark:text-black"
                : "border border-neutral-300 dark:border-neutral-700 text-neutral-600 dark:text-neutral-300 hover:border-black dark:hover:border-white hover:text-black dark:hover:text-white"
            }`}
          >
            {d || "All difficulties"}
          </button>
        ))}
        <span className="mx-1 text-neutral-300">|</span>
        <button
          onClick={() => setSort(sort === "newest" ? "upvotes" : "newest")}
          className="rounded-full px-4 py-1.5 text-neutral-600 dark:text-neutral-300 hover:text-black dark:hover:text-white"
        >
          Sort: {sort === "newest" ? "newest" : "most upvoted"} ⇄
        </button>
        <label className="flex cursor-pointer items-center gap-1.5 rounded-full px-3 py-1.5 text-neutral-600 dark:text-neutral-300 hover:text-black dark:hover:text-white">
          <input
            type="checkbox"
            checked={featuredOnly}
            onChange={(e) => {
              setFeaturedOnly(e.target.checked);
              setPage(1);
            }}
            className="accent-black dark:accent-white"
          />
          Featured only
        </label>
      </div>

      {ideas.isPending && <Loading label="Loading ideas…" />}
      {ideas.isError && <ErrorState error={ideas.error} />}
      {ideas.data &&
        (ideas.data.items.length === 0 ? (
          <Empty message="No ideas yet — they are generated daily from detected trends, or generate some on-demand above." />
        ) : (
          <>
            <div className="grid gap-x-8 gap-y-6 sm:grid-cols-2">
              {ideas.data.items.map((idea) => (
                <IdeaCard key={idea.id} idea={idea} />
              ))}
            </div>
            <Pagination
              page={page}
              hasNext={ideas.data.has_next}
              total={ideas.data.total}
              onChange={setPage}
            />
          </>
        ))}
    </div>
  );
}

function RunDailyButton() {
  const queryClient = useQueryClient();
  const run = useMutation({
    mutationFn: runIdeasDaily,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["ideas"] }),
  });

  return (
    <div className="flex items-center gap-3">
      {run.isError && (
        <span className="text-sm text-rose-600 dark:text-rose-400">
          {run.error instanceof Error ? run.error.message : "Run failed"}
        </span>
      )}
      {run.isSuccess && (
        <span className="text-sm text-emerald-700 dark:text-emerald-400">
          {run.data.ideas ?? 0} idea(s) from {run.data.trends ?? 0} trend(s).
        </span>
      )}
      <button
        onClick={() => run.mutate()}
        disabled={run.isPending}
        className="rounded-full bg-black dark:bg-white px-5 py-2 text-[15px] font-medium text-white dark:text-black transition-colors hover:bg-neutral-700 dark:hover:bg-neutral-300 disabled:opacity-40"
        title="Generate ideas for the hottest current trends"
      >
        {run.isPending ? "Generating… (~2 min)" : "Generate from trends"}
      </button>
    </div>
  );
}

function GenerateForm() {
  const queryClient = useQueryClient();
  const [topic, setTopic] = useState("");
  const [constraints, setConstraints] = useState("");

  const generate = useMutation({
    mutationFn: () => generateIdeas(topic.trim(), constraints.trim()),
    onSuccess: () => {
      setTopic("");
      queryClient.invalidateQueries({ queryKey: ["ideas"] });
    },
  });

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (topic.trim().length >= 3 && !generate.isPending) generate.mutate();
      }}
      className="mb-7 border-l-4 border-black dark:border-white bg-neutral-50 dark:bg-neutral-900 p-5"
    >
      <h2 className="text-sm font-bold uppercase tracking-wider text-black dark:text-white">
        Generate ideas on demand
      </h2>
      <div className="mt-3 flex flex-col gap-2 sm:flex-row">
        <input
          value={topic}
          onChange={(e) => setTopic(e.target.value)}
          placeholder='Topic — e.g. "ESP32 + edge AI"'
          className="flex-1 rounded-md border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-900 px-3 py-2 text-[15px] placeholder:text-neutral-400 focus:border-black dark:focus:border-white focus:outline-none"
        />
        <input
          value={constraints}
          onChange={(e) => setConstraints(e.target.value)}
          placeholder='Constraints — e.g. "solo dev, <$1K" (optional)'
          className="flex-1 rounded-md border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-900 px-3 py-2 text-[15px] placeholder:text-neutral-400 focus:border-black dark:focus:border-white focus:outline-none"
        />
        <button
          type="submit"
          disabled={generate.isPending || topic.trim().length < 3}
          className="rounded-md bg-black dark:bg-white px-5 py-2 text-[15px] font-medium text-white dark:text-black transition-colors hover:bg-neutral-700 dark:hover:bg-neutral-300 disabled:opacity-40"
        >
          {generate.isPending ? "Generating… (~20s)" : "Generate"}
        </button>
      </div>
      {generate.isError && (
        <p className="mt-2 text-sm text-rose-600 dark:text-rose-400">
          {generate.error instanceof Error
            ? generate.error.message
            : "Generation failed"}
        </p>
      )}
      {generate.isSuccess && (
        <p className="mt-2 text-sm text-emerald-700 dark:text-emerald-400">
          {generate.data.length > 0
            ? `${generate.data.length} idea(s) survived the AI critique — see below.`
            : "The AI critique rejected all candidates this time — try a different topic."}
        </p>
      )}
    </form>
  );
}
