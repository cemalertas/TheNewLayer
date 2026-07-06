"use client";

import {
  useMutation,
  useQueries,
  useQueryClient,
} from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import {
  generateIdeasFromArticles,
  getArticle,
  saveIdea,
  type IdeaDraft,
} from "@/lib/api";
import { buildStoriesPrompt, downloadMarkdown } from "@/lib/ideaPrompt";
import type { ArticleDetail } from "@/lib/types";
import { ArticleCard } from "@/components/articles/ArticleCard";
import { DifficultyBadge, TagChip } from "@/components/ui/Badge";
import { Empty, ErrorState, Loading } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";

export default function CombinePage() {
  return (
    <Suspense fallback={<Loading label="Loading selection…" />}>
      <CombineView />
    </Suspense>
  );
}

function CombineView() {
  const params = useSearchParams();
  const ids = (params.get("ids") ?? "").split(",").filter(Boolean);
  const [copied, setCopied] = useState(false);
  const toast = useToast();

  const queries = useQueries({
    queries: ids.map((id) => ({
      queryKey: ["article", id],
      queryFn: () => getArticle(id),
    })),
  });

  const generate = useMutation({
    mutationFn: () => generateIdeasFromArticles(ids),
    onError: (error) =>
      toast(
        "error",
        error instanceof Error ? error.message : "Idea generation failed",
      ),
    onSuccess: (drafts) => {
      if (drafts.length === 0) {
        toast(
          "error",
          "The AI critique rejected all candidates — try a different mix of stories.",
        );
      } else {
        toast("success", `Generated ${drafts.length} idea draft(s) — review below.`);
      }
    },
  });

  if (ids.length < 2) {
    return (
      <Empty message="Nothing to combine — go to the feed, press “Combine stories”, and tick at least two articles." />
    );
  }

  const loading = queries.some((q) => q.isPending);
  const firstError = queries.find((q) => q.isError)?.error;
  const articles = queries
    .map((q) => q.data)
    .filter((a): a is ArticleDetail => Boolean(a));

  if (loading) return <Loading label={`Loading ${ids.length} stories…`} />;
  if (articles.length < 2 && firstError)
    return <ErrorState error={firstError} />;

  const prompt = buildStoriesPrompt(articles);

  async function copyPrompt() {
    await navigator.clipboard.writeText(prompt);
    setCopied(true);
    setTimeout(() => setCopied(false), 2500);
  }

  return (
    <div>
      <Link
        href="/"
        className="text-sm text-neutral-500 dark:text-neutral-400 underline-offset-2 hover:text-black dark:hover:text-white hover:underline"
      >
        ← Back to feed
      </Link>

      <h1 className="font-display mt-4 text-3xl font-bold text-black dark:text-white">
        Combine {articles.length} stories
      </h1>
      <p className="mt-2 max-w-3xl text-[15px] text-neutral-500 dark:text-neutral-400">
        Generate startup ideas from this exact combination right here, or
        copy the synthesis prompt into a stronger AI.
      </p>

      {/* ── Generate in-app ─────────────────────────────────── */}
      <div className="mt-6 border-l-4 border-black dark:border-white bg-neutral-50 dark:bg-neutral-900 p-5">
        <div className="flex flex-wrap items-center gap-3">
          <button
            onClick={() => generate.mutate()}
            disabled={generate.isPending}
            className="inline-flex h-9 items-center rounded-full bg-black dark:bg-white px-5 text-sm font-medium leading-none text-white dark:text-black transition-colors hover:bg-neutral-700 dark:hover:bg-neutral-300 disabled:opacity-40"
          >
            {generate.isPending
              ? "Generating… (~20s)"
              : generate.isSuccess
                ? "Regenerate"
                : "Generate startup idea"}
          </button>
          <span className="text-sm text-neutral-500 dark:text-neutral-400">
            Uses your configured AI to draft ideas grounded in these stories.
          </span>
        </div>

        {generate.isPending && (
          <div className="mt-4 space-y-2">
            {Array.from({ length: 3 }).map((_, i) => (
              <div
                key={i}
                className="h-4 animate-pulse rounded bg-neutral-200 dark:bg-neutral-700"
                style={{ width: `${90 - i * 15}%` }}
              />
            ))}
          </div>
        )}

        {(generate.data?.length ?? 0) > 0 && (
          <div className="mt-5 space-y-5">
            {generate.data!.map((draft) => (
              <DraftCard key={draft.title} draft={draft} />
            ))}
          </div>
        )}
      </div>

      {/* ── Or take it to a stronger AI ─────────────────────── */}
      <div className="mt-8 flex flex-wrap items-center gap-2">
        <button
          onClick={copyPrompt}
          className="inline-flex h-9 items-center rounded-full border border-neutral-300 dark:border-neutral-700 px-5 text-sm leading-none text-neutral-700 dark:text-neutral-300 transition-colors hover:border-black dark:hover:border-white hover:text-black dark:hover:text-white"
        >
          {copied ? "Copied ✓" : "Copy synthesis prompt"}
        </button>
        <button
          onClick={() =>
            downloadMarkdown(`combined-${articles.length}-stories.md`, prompt)
          }
          className="inline-flex h-9 items-center rounded-full border border-neutral-300 dark:border-neutral-700 px-5 text-sm leading-none text-neutral-700 dark:text-neutral-300 transition-colors hover:border-black dark:hover:border-white hover:text-black dark:hover:text-white"
        >
          Download .md
        </button>
        <span className="text-sm text-neutral-500 dark:text-neutral-400">
          For a deeper take, paste it into Claude / ChatGPT.
        </span>
      </div>

      <h2 className="font-display mb-4 mt-10 text-2xl font-bold text-black dark:text-white">
        The stories in this combination
      </h2>
      <div className="grid gap-x-8 gap-y-8 md:grid-cols-2">
        {articles.map((a) => (
          <ArticleCard key={a.id} article={a} />
        ))}
      </div>
    </div>
  );
}

function DraftCard({ draft }: { draft: IdeaDraft }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [saved, setSaved] = useState(false);

  const save = useMutation({
    mutationFn: () => saveIdea(draft),
    onSuccess: () => {
      setSaved(true);
      // New idea shows up on the Ideas page without a refresh
      queryClient.invalidateQueries({ queryKey: ["ideas"] });
      toast("success", `Saved “${draft.title}” to Ideas`);
    },
    onError: (error) =>
      toast(
        "error",
        error instanceof Error ? error.message : "Couldn’t save the idea",
      ),
  });

  const facts: [string, string | null][] = [
    ["Problem", draft.problem_solved],
    ["Market", draft.market_size],
    ["Time to MVP", draft.time_to_mvp],
    ["Revenue", draft.revenue_model],
    ["Cost to start", draft.estimated_cost_to_start],
  ];

  return (
    <article className="rounded-md border border-neutral-200 dark:border-neutral-800 bg-white dark:bg-neutral-950 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <DifficultyBadge difficulty={draft.difficulty} />
          </div>
          <h3 className="font-display mt-1.5 text-xl font-bold text-black dark:text-white">
            {draft.title}
          </h3>
        </div>
        <button
          onClick={() => save.mutate()}
          disabled={save.isPending || saved}
          className={`inline-flex h-9 shrink-0 items-center rounded-full px-5 text-sm font-medium leading-none transition-colors disabled:opacity-70 ${
            saved
              ? "border border-emerald-600 text-emerald-700 dark:text-emerald-400"
              : "bg-black dark:bg-white text-white dark:text-black hover:bg-neutral-700 dark:hover:bg-neutral-300"
          }`}
        >
          {saved ? "Saved ✓" : save.isPending ? "Saving…" : "Save idea"}
        </button>
      </div>

      <p className="mt-2 text-[15px] leading-relaxed text-neutral-600 dark:text-neutral-300">
        {draft.description}
      </p>

      <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-[13px] text-neutral-500 dark:text-neutral-400">
        {facts
          .filter(([, v]) => v)
          .map(([label, value]) => (
            <span key={label}>
              <strong className="text-neutral-700 dark:text-neutral-300">{label}:</strong>{" "}
              {value}
            </span>
          ))}
      </div>

      {(draft.tech_stack?.length ?? 0) > 0 && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {draft.tech_stack!.map((tech) => (
            <TagChip key={tech} tag={tech} />
          ))}
        </div>
      )}
    </article>
  );
}
