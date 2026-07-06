"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useRef } from "react";
import {
  arxivPdfUrl,
  faviconUrl,
  fetchArticleContent,
  getArticle,
  hostname,
  summarizeArticle,
  timeAgo,
  videoEmbedUrl,
} from "@/lib/api";
import { DomainBadge, TagChip } from "@/components/ui/Badge";
import { ScoreBar } from "@/components/ui/ScoreBar";
import { ErrorState, Loading } from "@/components/ui/States";

export function ArticleDetail({ id }: { id: string }) {
  const queryClient = useQueryClient();
  const article = useQuery({
    queryKey: ["article", id],
    queryFn: () => getArticle(id),
  });

  const summarize = useMutation({
    mutationFn: () => summarizeArticle(id),
    onSuccess: (updated) => {
      queryClient.setQueryData(["article", id], updated);
    },
  });

  const fetchContent = useMutation({
    mutationFn: () => fetchArticleContent(id),
    onSuccess: (updated) => {
      queryClient.setQueryData(["article", id], updated);
    },
  });

  // Kick off summarization when the article has no REAL summary yet.
  // Feeds like Slashdot put the whole post in their description, so a
  // "summary" that is very long or identical to the content is raw feed
  // text, not an AI summary — replace it (classification comes along too).
  const requested = useRef(false);
  const needsSummary = article.data
    ? !article.data.summary ||
      article.data.summary.length > 600 ||
      article.data.summary.trim() === (article.data.content ?? "").trim()
    : false;
  useEffect(() => {
    if (needsSummary && !requested.current) {
      requested.current = true;
      summarize.mutate();
    }
  }, [needsSummary, summarize]);

  // Backfilled arXiv papers store only the abstract (content == summary);
  // pull the paper's full text the first time it is opened.
  const contentRequested = useRef(false);
  const needsContent = article.data
    ? !article.data.content ||
      article.data.content.trim() === (article.data.summary ?? "").trim()
    : false;
  useEffect(() => {
    if (needsContent && !contentRequested.current) {
      contentRequested.current = true;
      fetchContent.mutate();
    }
  }, [needsContent, fetchContent]);

  if (article.isPending) return <Loading label="Loading article…" />;
  if (article.isError) return <ErrorState error={article.error} />;

  const a = article.data;
  const paragraphs = (a.content ?? "")
    .split(/\n{2,}|\r\n{2,}/)
    .map((p) => p.trim())
    .filter(Boolean);

  return (
    <div className="mx-auto max-w-2xl">
      <Link
        href="/"
        className="text-sm text-neutral-500 dark:text-neutral-400 underline-offset-2 hover:text-black dark:hover:text-white hover:underline"
      >
        ← Feed
      </Link>

      <div className="mt-5 flex flex-wrap items-center gap-2 text-[13px] text-neutral-500 dark:text-neutral-400">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={faviconUrl(a.url)} alt="" className="size-4 rounded-sm" />
        <span className="font-semibold uppercase tracking-wide text-neutral-600 dark:text-neutral-300">
          {hostname(a.url)}
        </span>
        {a.author && (
          <>
            <span>·</span>
            <span>{a.author}</span>
          </>
        )}
        <span>·</span>
        <span>{timeAgo(a.published_at ?? a.scraped_at)}</span>
        <DomainBadge domain={a.domain} />
      </div>

      <h1 className="font-display mt-3 text-4xl font-bold leading-tight text-balance text-black dark:text-white">
        {a.title}
      </h1>

      <div className="mt-4 flex flex-wrap items-center gap-3">
        <div className="flex flex-wrap gap-1.5">
          {(a.tags ?? []).map((tag) => (
            <TagChip key={tag} tag={tag} />
          ))}
        </div>
        {a.novelty_score !== null && (
          <div className="flex gap-4">
            <ScoreBar label="novelty" value={a.novelty_score} />
            {a.commercial_potential !== null && (
              <ScoreBar label="commercial" value={a.commercial_potential} />
            )}
          </div>
        )}
      </div>

      {/* ── Media ───────────────────────────────────────────── */}
      {(() => {
        const embed = a.video_url ? videoEmbedUrl(a.video_url) : null;
        if (embed) {
          return (
            <div className="mt-7 aspect-video overflow-hidden rounded-md border border-neutral-200 dark:border-neutral-800">
              <iframe
                src={embed}
                title="Article video"
                className="size-full"
                allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                allowFullScreen
              />
            </div>
          );
        }
        if (a.image_url) {
          return (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={a.image_url}
              alt=""
              className="mt-7 max-h-[28rem] w-full rounded-md border border-neutral-200 dark:border-neutral-800 object-cover"
            />
          );
        }
        return null;
      })()}
      {a.video_url && !videoEmbedUrl(a.video_url) && (
        <a
          href={a.video_url}
          target="_blank"
          rel="noopener noreferrer"
          className="mt-3 inline-flex items-center gap-1.5 text-[15px] font-medium text-black dark:text-white underline underline-offset-2 hover:text-neutral-600"
        >
          ▶ Watch the video from this article
        </a>
      )}

      {/* ── AI summary ──────────────────────────────────────── */}
      <section className="mt-8 border-l-4 border-black dark:border-white bg-neutral-50 dark:bg-neutral-900 p-5">
        <h2 className="text-xs font-bold uppercase tracking-[0.2em] text-neutral-500 dark:text-neutral-400">
          AI summary
        </h2>
        {summarize.isPending ? (
          <p className="mt-2 animate-pulse text-[15px] text-neutral-500 dark:text-neutral-400">
            Generating summary…
          </p>
        ) : a.summary && !needsSummary ? (
          <p className="mt-2 text-[16px] leading-relaxed text-neutral-800 dark:text-neutral-200">
            {a.summary}
          </p>
        ) : summarize.isError ? (
          <div className="mt-2 text-[15px] text-neutral-600 dark:text-neutral-300">
            <p>
              Couldn’t generate a summary right now
              {summarize.error.message.includes("rate_limit") ||
              summarize.error.message.includes("429")
                ? " — the AI provider’s rate limit is exhausted. It resets shortly; try again in a few minutes."
                : `: ${summarize.error.message.slice(0, 160)}`}
            </p>
            <button
              onClick={() => summarize.mutate()}
              className="mt-2 rounded-md border border-neutral-300 dark:border-neutral-700 px-3 py-1 text-sm hover:border-black dark:hover:border-white"
            >
              Retry
            </button>
          </div>
        ) : (
          <p className="mt-2 text-[15px] text-neutral-500 dark:text-neutral-400">No summary yet.</p>
        )}
      </section>

      {/* ── Full content ────────────────────────────────────── */}
      {needsContent && fetchContent.isPending ? (
        <div className="mt-8 space-y-3">
          <p className="animate-pulse text-[15px] text-neutral-500 dark:text-neutral-400">
            Fetching the full text from {hostname(a.url)}…
          </p>
          {Array.from({ length: 5 }).map((_, i) => (
            <div
              key={i}
              className="h-4 animate-pulse rounded bg-neutral-100 dark:bg-neutral-800"
              style={{ width: `${95 - i * 7}%` }}
            />
          ))}
        </div>
      ) : paragraphs.length > 0 ? (
        <section className="font-display mt-8 space-y-5 text-[19px] leading-[1.8] text-neutral-800 dark:text-neutral-200">
          {needsContent && arxivPdfUrl(a.url) && (
            <p className="font-sans text-sm text-neutral-500 dark:text-neutral-400">
              Only the abstract is available — the full text couldn’t be
              fetched for this paper. Use the PDF link below.
            </p>
          )}
          {paragraphs.map((p, i) => (
            <p key={i}>{p}</p>
          ))}
        </section>
      ) : (
        <p className="mt-8 text-[15px] text-neutral-500 dark:text-neutral-400">
          Full text couldn’t be extracted for this article — use the original
          link below.
        </p>
      )}

      {/* ── Figures ─────────────────────────────────────────── */}
      {(a.images?.length ?? 0) > 0 && (
        <section className="mt-10">
          <h2 className="text-xs font-bold uppercase tracking-[0.2em] text-neutral-500 dark:text-neutral-400">
            Figures ({a.images!.length})
          </h2>
          <div className="mt-3 grid gap-4 sm:grid-cols-2">
            {a.images!.map((src) => (
              <a
                key={src}
                href={src}
                target="_blank"
                rel="noopener noreferrer"
                className="block overflow-hidden rounded-md border border-neutral-200 dark:border-neutral-800 bg-white p-2 transition-colors hover:border-black dark:hover:border-white"
                title="Open full size"
              >
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={src}
                  alt=""
                  loading="lazy"
                  className="max-h-80 w-full object-contain"
                />
              </a>
            ))}
          </div>
        </section>
      )}

      <div className="mt-10 flex flex-wrap gap-3">
        <a
          href={a.url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1.5 rounded-full bg-black dark:bg-white px-5 py-2 text-[15px] font-medium text-white dark:text-black transition-colors hover:bg-neutral-700 dark:hover:bg-neutral-300"
        >
          Read original on {hostname(a.url)} ↗
        </a>
        {arxivPdfUrl(a.url) && (
          <a
            href={arxivPdfUrl(a.url)!}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 rounded-full border border-neutral-300 dark:border-neutral-700 px-5 py-2 text-[15px] text-neutral-700 dark:text-neutral-300 transition-colors hover:border-black dark:hover:border-white hover:text-black dark:hover:text-white"
          >
            View PDF ↗
          </a>
        )}
      </div>
    </div>
  );
}
