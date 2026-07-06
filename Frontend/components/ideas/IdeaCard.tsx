"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { deleteIdea, upvoteIdea } from "@/lib/api";
import type { Idea, Page } from "@/lib/types";
import { DifficultyBadge, TagChip } from "@/components/ui/Badge";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";

export function IdeaCard({
  idea,
  selectable = false,
  selected = false,
  onToggleSelect,
}: {
  idea: Idea;
  selectable?: boolean;
  selected?: boolean;
  onToggleSelect?: (id: string) => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [confirmOpen, setConfirmOpen] = useState(false);

  const upvote = useMutation({
    mutationFn: () => upvoteIdea(idea.id),
    // Optimistic update: bump the count immediately in every ideas list
    onMutate: async () => {
      await queryClient.cancelQueries({ queryKey: ["ideas"] });
      queryClient.setQueriesData<Page<Idea>>(
        { queryKey: ["ideas"] },
        (old) =>
          old && {
            ...old,
            items: old.items.map((i) =>
              i.id === idea.id ? { ...i, upvotes: i.upvotes + 1 } : i,
            ),
          },
      );
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["ideas"] }),
  });

  const remove = useMutation({
    mutationFn: () => deleteIdea(idea.id),
    onSuccess: () => {
      setConfirmOpen(false);
      // Remove from every cached ideas list immediately — no refresh needed
      queryClient.setQueriesData<Page<Idea>>(
        { queryKey: ["ideas"] },
        (old) =>
          old && {
            ...old,
            items: old.items.filter((i) => i.id !== idea.id),
            total: Math.max(0, old.total - 1),
          },
      );
      queryClient.invalidateQueries({ queryKey: ["ideas"] });
      toast("success", `Deleted “${idea.title}”`);
    },
    onError: (error) => {
      setConfirmOpen(false);
      toast(
        "error",
        error instanceof Error ? error.message : "Couldn’t delete the idea",
      );
    },
  });

  return (
    <article
      className={`flex flex-col border-b pb-6 ${
        selected
          ? "border-black dark:border-white"
          : "border-neutral-200 dark:border-neutral-800"
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          {selectable && (
            <input
              type="checkbox"
              checked={selected}
              onChange={() => onToggleSelect?.(idea.id)}
              className="size-4 accent-black dark:accent-white"
              title="Select for combining"
            />
          )}
          {idea.is_featured && (
            <span className="rounded-full bg-black dark:bg-white px-2.5 py-0.5 text-xs font-medium text-white dark:text-black">
              ★ Featured
            </span>
          )}
          <DifficultyBadge difficulty={idea.difficulty} />
          {idea.time_to_mvp && (
            <span className="text-[13px] text-neutral-500 dark:text-neutral-400">
              ⏱ {idea.time_to_mvp}
            </span>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          <button
            onClick={() => upvote.mutate()}
            disabled={upvote.isPending}
            className="flex items-center gap-1 rounded-full border border-neutral-300 dark:border-neutral-700 px-2.5 py-1 text-sm text-neutral-600 dark:text-neutral-300 transition-colors hover:border-black dark:hover:border-white hover:text-black dark:hover:text-white"
            title="Upvote"
          >
            ▲ {idea.upvotes}
          </button>
          <button
            onClick={() => setConfirmOpen(true)}
            disabled={remove.isPending}
            className="flex items-center rounded-full border border-neutral-300 dark:border-neutral-700 px-2.5 py-1 text-sm text-neutral-400 dark:text-neutral-500 transition-colors hover:border-rose-500 hover:text-rose-600 dark:hover:text-rose-400 disabled:opacity-40"
            title="Delete this idea"
          >
            ✕
          </button>
        </div>
      </div>

      <ConfirmDialog
        open={confirmOpen}
        title="Delete idea"
        message={`Are you sure you want to delete “${idea.title}”? This action cannot be undone.`}
        busy={remove.isPending}
        onConfirm={() => remove.mutate()}
        onCancel={() => setConfirmOpen(false)}
      />

      <h3 className="font-display mt-2.5 text-xl font-bold leading-snug text-black dark:text-white">
        <Link href={`/ideas/${idea.id}`} className="hover:underline">
          {idea.title}
        </Link>
      </h3>

      <p className="mt-2 line-clamp-3 text-[15px] leading-relaxed text-neutral-600 dark:text-neutral-300">
        {idea.description}
      </p>

      <div className="mt-auto pt-3">
        {idea.revenue_model && (
          <div className="text-[13px] text-neutral-500 dark:text-neutral-400">
            💰 {idea.revenue_model}
          </div>
        )}
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          {(idea.tech_stack ?? []).slice(0, 6).map((tech) => (
            <TagChip key={tech} tag={tech} />
          ))}
          {(idea.source_article_ids?.length ?? 0) > 0 && (
            <Link
              href={`/ideas/${idea.id}`}
              className="ml-auto text-[13px] text-neutral-500 dark:text-neutral-400 underline-offset-2 hover:text-black dark:hover:text-white hover:underline"
            >
              inspired by {idea.source_article_ids!.length} articles →
            </Link>
          )}
        </div>
      </div>
    </article>
  );
}
