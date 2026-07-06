"use client";

import Link from "next/link";
import { useState } from "react";
import { faviconUrl, hostname, timeAgo } from "@/lib/api";
import type { Article } from "@/lib/types";
import { DomainBadge, TagChip } from "@/components/ui/Badge";

const THUMB_GRADIENTS: Record<string, string> = {
  "AI/ML":
    "from-violet-100 to-fuchsia-50 text-violet-700 dark:from-violet-500/20 dark:to-fuchsia-500/5 dark:text-violet-300",
  "Software Engineering":
    "from-sky-100 to-cyan-50 text-sky-700 dark:from-sky-500/20 dark:to-cyan-500/5 dark:text-sky-300",
  "Embedded Systems":
    "from-amber-100 to-orange-50 text-amber-700 dark:from-amber-500/20 dark:to-orange-500/5 dark:text-amber-300",
  "CS Theory":
    "from-emerald-100 to-teal-50 text-emerald-700 dark:from-emerald-500/20 dark:to-teal-500/5 dark:text-emerald-300",
  "Defense Tech":
    "from-rose-100 to-red-50 text-rose-700 dark:from-rose-500/20 dark:to-red-500/5 dark:text-rose-300",
  "General Tech":
    "from-neutral-100 to-neutral-50 text-neutral-600 dark:from-neutral-500/20 dark:to-neutral-500/5 dark:text-neutral-300",
};

/** Category-colored placeholder tile (no image / loading / load failure). */
function DomainThumb({
  article,
  className = "h-24 w-32",
}: {
  article: Article;
  className?: string;
}) {
  const isPaper = article.url.includes("arxiv.org");
  const label = isPaper
    ? "arXiv"
    : article.domain
      ? article.domain.split(" ")[0]
      : "News";
  const gradient =
    THUMB_GRADIENTS[article.domain ?? ""] ?? THUMB_GRADIENTS["General Tech"];
  return (
    <span
      className={`flex items-center justify-center rounded-md border border-neutral-200 dark:border-neutral-800 bg-gradient-to-br font-display text-base font-semibold italic ${gradient} ${className}`}
    >
      {label}
    </span>
  );
}

/**
 * Article thumbnail with graceful loading: the category placeholder shows
 * underneath until the real image loads, and stays if it never does —
 * no broken-image icons.
 */
function SmartThumb({
  article,
  className = "h-24 w-32",
}: {
  article: Article;
  className?: string;
}) {
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState(false);

  if (!article.image_url || failed) {
    return <DomainThumb article={article} className={className} />;
  }
  return (
    <span className={`relative block ${className}`}>
      {!loaded && (
        <DomainThumb
          article={article}
          className="absolute inset-0 h-full w-full"
        />
      )}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={article.image_url}
        alt=""
        loading="lazy"
        onLoad={() => setLoaded(true)}
        onError={() => setFailed(true)}
        className={`h-full w-full rounded-md border border-neutral-200 dark:border-neutral-800 object-cover transition-opacity ${
          loaded ? "opacity-100" : "opacity-0"
        }`}
      />
    </span>
  );
}

/** Source favicon that hides itself instead of showing a broken icon. */
function Favicon({ url }: { url: string }) {
  const [failed, setFailed] = useState(false);
  if (failed) {
    return (
      <span className="inline-block size-4 rounded-sm bg-neutral-200 dark:bg-neutral-700" />
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={faviconUrl(url)}
      alt=""
      className="size-4 rounded-sm"
      loading="lazy"
      onError={() => setFailed(true)}
    />
  );
}

function ScorePill({ label, value }: { label: string; value: number }) {
  const color =
    value >= 7
      ? "text-emerald-700 dark:text-emerald-400 border-emerald-300 dark:border-emerald-700"
      : value >= 4
        ? "text-amber-700 dark:text-amber-400 border-amber-300 dark:border-amber-700"
        : "text-neutral-500 dark:text-neutral-400 border-neutral-300 dark:border-neutral-700";
  return (
    <span
      title={`${label}: ${value}/10`}
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs tabular-nums ${color}`}
    >
      {label} {value}
    </span>
  );
}

function SourceLine({ article }: { article: Article }) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-[13px] text-neutral-500 dark:text-neutral-400">
      <Favicon url={article.url} />
      <span className="font-semibold uppercase tracking-wide text-neutral-600 dark:text-neutral-300">
        {hostname(article.url)}
      </span>
      <span>·</span>
      <span>{timeAgo(article.published_at ?? article.scraped_at)}</span>
      <DomainBadge domain={article.domain} />
      <a
        href={article.url}
        target="_blank"
        rel="noopener noreferrer"
        className="ml-auto text-neutral-400 dark:text-neutral-500 transition-colors hover:text-black dark:hover:text-white"
        title="Open original article"
      >
        ↗
      </a>
    </div>
  );
}

export function ArticleCard({
  article,
  selectable = false,
  selected = false,
  onToggleSelect,
}: {
  article: Article;
  selectable?: boolean;
  selected?: boolean;
  onToggleSelect?: (id: string) => void;
}) {
  return (
    <article
      className={`group border-b pb-8 ${
        selected
          ? "border-black dark:border-white"
          : "border-neutral-200 dark:border-neutral-800"
      }`}
    >
      <div className="flex items-center gap-2.5">
        {selectable && (
          <input
            type="checkbox"
            checked={selected}
            onChange={() => onToggleSelect?.(article.id)}
            className="size-4 shrink-0 accent-black dark:accent-white"
            title="Select for combining"
          />
        )}
        <div className="min-w-0 flex-1">
          <SourceLine article={article} />
        </div>
      </div>

      <div className="mt-3 flex gap-5">
        <div className="min-w-0 flex-1">
          <h3 className="font-display text-[22px] font-bold leading-snug text-black dark:text-white">
            <Link
              href={`/articles/${article.id}`}
              className="transition-colors group-hover:underline"
            >
              {article.title}
              {article.video_url && (
                <span className="ml-1.5 align-middle text-sm" title="Has video">
                  ▶
                </span>
              )}
            </Link>
          </h3>

          {article.summary && (
            <p className="mt-2 line-clamp-3 text-[15px] leading-relaxed text-neutral-600 dark:text-neutral-300">
              {article.summary}
            </p>
          )}
        </div>

        <Link
          href={`/articles/${article.id}`}
          className="hidden shrink-0 sm:block"
        >
          <SmartThumb article={article} />
        </Link>
      </div>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1.5">
          {(article.tags ?? []).slice(0, 4).map((tag) => (
            <TagChip key={tag} tag={tag} />
          ))}
        </div>
        {article.novelty_score !== null && (
          <div className="flex gap-1.5">
            <ScorePill label="novelty" value={article.novelty_score} />
            {article.commercial_potential !== null && (
              <ScorePill label="market" value={article.commercial_potential} />
            )}
          </div>
        )}
      </div>
    </article>
  );
}

/** Large lead-story treatment for the top of the feed. */
export function HeroArticleCard({ article }: { article: Article }) {
  return (
    <article className="group border-y-4 border-double border-black dark:border-white py-8">
      <div className="flex flex-col gap-6 sm:flex-row">
        <div className="flex-1">
          <div className="text-xs font-bold uppercase tracking-[0.25em] text-neutral-500 dark:text-neutral-400">
            Latest story
          </div>

          <h2 className="font-display mt-3 text-3xl font-bold leading-tight text-balance text-black dark:text-white sm:text-[42px] sm:leading-[1.15]">
            <Link
              href={`/articles/${article.id}`}
              className="group-hover:underline"
            >
              {article.title}
            </Link>
          </h2>

          {article.summary && (
            <p className="mt-4 max-w-2xl text-[17px] leading-relaxed text-neutral-600 dark:text-neutral-300">
              {article.summary}
            </p>
          )}

          <div className="mt-5">
            <SourceLine article={article} />
          </div>
        </div>

        {article.image_url && (
          <Link
            href={`/articles/${article.id}`}
            className="relative block shrink-0 sm:w-2/5"
          >
            <SmartThumb
              article={article}
              className="h-56 w-full sm:h-full sm:max-h-80 sm:min-h-56"
            />
            {article.video_url && (
              <span className="absolute inset-0 flex items-center justify-center">
                <span className="rounded-full bg-black/70 px-4 py-2 text-sm text-white">
                  ▶ Video
                </span>
              </span>
            )}
          </Link>
        )}
      </div>
    </article>
  );
}
