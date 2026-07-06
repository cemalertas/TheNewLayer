// Typed fetch wrappers for the FastAPI backend.

import type {
  Article,
  ArticleDetail,
  Idea,
  Page,
  Source,
  Stats,
  Trend,
} from "./types";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8008";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(response.status, detail);
  }
  return response.json() as Promise<T>;
}

function qs(params: Record<string, string | number | boolean | undefined>) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const str = search.toString();
  return str ? `?${str}` : "";
}

// ── Articles ───────────────────────────────────────────────────────

export function getArticles(params: {
  page?: number;
  page_size?: number;
  domain?: string;
  tag?: string;
  source_id?: string;
  content?: "news" | "papers";
}) {
  return request<Page<Article>>(`/api/articles${qs(params)}`);
}

export function searchArticles(q: string, page = 1) {
  return request<Page<Article>>(`/api/articles/search${qs({ q, page })}`);
}

export function getArticle(id: string) {
  return request<ArticleDetail>(`/api/articles/${id}`);
}

export function summarizeArticle(id: string) {
  return request<ArticleDetail>(`/api/articles/${id}/summarize`, {
    method: "POST",
  });
}

export function fetchArticleContent(id: string) {
  return request<ArticleDetail>(`/api/articles/${id}/fetch-content`, {
    method: "POST",
  });
}

/** PDF link for arXiv abstract URLs, else null. */
export function arxivPdfUrl(url: string): string | null {
  const m = url.match(/arxiv\.org\/abs\/([\w.\-/]+)$/i);
  return m ? `https://arxiv.org/pdf/${m[1]}` : null;
}

// ── Sources ────────────────────────────────────────────────────────

export function getSources(params: { page?: number; page_size?: number }) {
  return request<Page<Source>>(`/api/sources${qs(params)}`);
}

export function triggerScrape(sourceId: string) {
  return request<{ queued: boolean; task_id: string }>(
    `/api/sources/${sourceId}/scrape`,
    { method: "POST" },
  );
}

// ── Trends ─────────────────────────────────────────────────────────

export function getTrends(page = 1) {
  return request<Page<Trend>>(`/api/trends${qs({ page })}`);
}

export function detectTrendsNow() {
  return request<{ status: string; articles?: number; trends?: number; refreshed?: number }>(
    `/api/trends/detect`,
    { method: "POST" },
  );
}

export function getTrend(id: string) {
  return request<Trend>(`/api/trends/${id}`);
}

export function getTrendArticles(id: string) {
  return request<Article[]>(`/api/trends/${id}/articles`);
}

// ── Ideas ──────────────────────────────────────────────────────────

export function getIdeas(params: {
  page?: number;
  difficulty?: string;
  featured_only?: boolean;
  sort?: "newest" | "upvotes";
}) {
  return request<Page<Idea>>(`/api/ideas${qs(params)}`);
}

export function getIdea(id: string) {
  return request<Idea>(`/api/ideas/${id}`);
}

export function getIdeaArticles(id: string) {
  return request<Article[]>(`/api/ideas/${id}/articles`);
}

export function upvoteIdea(id: string) {
  return request<Idea>(`/api/ideas/${id}/upvote`, { method: "POST" });
}

export interface IdeaDraft {
  title: string;
  description: string;
  problem_solved: string | null;
  tech_stack: string[] | null;
  market_size: string | null;
  difficulty: "Low" | "Medium" | "High" | null;
  time_to_mvp: string | null;
  revenue_model: string | null;
  estimated_cost_to_start: string | null;
  source_article_ids: string[] | null;
}

export function generateIdeasFromArticles(articleIds: string[]) {
  return request<IdeaDraft[]>(`/api/ideas/generate-from-articles`, {
    method: "POST",
    body: JSON.stringify({ article_ids: articleIds }),
  });
}

export function saveIdea(draft: IdeaDraft) {
  return request<Idea>(`/api/ideas`, {
    method: "POST",
    body: JSON.stringify(draft),
  });
}

export async function deleteIdea(id: string): Promise<void> {
  const response = await fetch(`${API_BASE}/api/ideas/${id}`, {
    method: "DELETE",
  });
  if (!response.ok) throw new ApiError(response.status, response.statusText);
}

export function runIdeasDaily() {
  return request<{ status: string; trends?: number; ideas?: number }>(
    `/api/ideas/run-daily`,
    { method: "POST" },
  );
}

export function generateIdeas(topic: string, constraints?: string) {
  return request<Idea[]>(`/api/ideas/generate`, {
    method: "POST",
    body: JSON.stringify({ topic, constraints: constraints || null }),
  });
}

// ── Stats ──────────────────────────────────────────────────────────

export function getStats() {
  return request<Stats>(`/api/stats`);
}

// ── App settings (runtime LLM provider/model switching) ───────────

export interface AppSettings {
  llm_provider: string;
  providers_with_keys: Record<string, boolean>;
  groq_model: string;
  groq_fast_model: string;
  anthropic_model: string;
  openai_model: string;
  defaults: Record<string, string>;
}

export function getAppSettings() {
  return request<AppSettings>(`/api/settings`);
}

export function updateAppSettings(body: Partial<Omit<AppSettings, "providers_with_keys" | "defaults">>) {
  return request<AppSettings>(`/api/settings`, {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

// ── Helpers ────────────────────────────────────────────────────────

/** Bare hostname of an article URL — used as the "source" label. */
export function hostname(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/** Tiny favicon for a source site (Google favicon proxy). */
export function faviconUrl(url: string): string {
  return `https://www.google.com/s2/favicons?domain=${hostname(url)}&sz=32`;
}

/** Embeddable iframe URL for a YouTube/Vimeo video link, else null. */
export function videoEmbedUrl(url: string): string | null {
  const yt = url.match(
    /(?:youtube(?:-nocookie)?\.com\/(?:watch\?.*?v=|embed\/|shorts\/)|youtu\.be\/)([\w-]{6,})/,
  );
  if (yt) return `https://www.youtube-nocookie.com/embed/${yt[1]}`;
  const vimeo = url.match(/(?:player\.)?vimeo\.com\/(?:video\/)?(\d+)/);
  if (vimeo) return `https://player.vimeo.com/video/${vimeo[1]}`;
  return null;
}

export function timeAgo(iso: string | null): string {
  if (!iso) return "—";
  const seconds = (Date.now() - new Date(iso).getTime()) / 1000;
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  if (seconds < 604800) return `${Math.floor(seconds / 86400)}d ago`;
  return new Date(iso).toLocaleDateString();
}
