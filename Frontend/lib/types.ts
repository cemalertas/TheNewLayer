// API types — mirror Backend/app/api/schemas.py

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  has_next: boolean;
}

export interface Article {
  id: string;
  source_id: string | null;
  url: string;
  title: string;
  summary: string | null;
  author: string | null;
  image_url: string | null;
  video_url: string | null;
  published_at: string | null;
  scraped_at: string;
  domain: string | null;
  tags: string[] | null;
  novelty_score: number | null;
  commercial_potential: number | null;
  is_classified: boolean;
}

export interface ArticleDetail extends Article {
  content: string | null;
  images: string[] | null;
}

export interface Source {
  id: string;
  name: string;
  url: string;
  feed_url: string | null;
  category: string;
  scrape_method: string;
  is_active: boolean;
  last_scraped_at: string | null;
  scrape_interval_hours: number;
}

export interface Trend {
  id: string;
  title: string;
  description: string | null;
  domain: string | null;
  article_ids: string[] | null;
  heat_score: number;
  detected_at: string;
  expires_at: string | null;
}

export interface Idea {
  id: string;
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
  trend_id: string | null;
  upvotes: number;
  is_featured: boolean;
  created_at: string;
}

export interface Stats {
  articles_total: number;
  articles_today: number;
  articles_unclassified: number;
  sources_total: number;
  sources_active: number;
  trends_total: number;
  ideas_total: number;
}

export const DOMAINS = [
  "AI/ML",
  "Software Engineering",
  "Embedded Systems",
  "CS Theory",
  "Defense Tech",
  "General Tech",
] as const;

export type Domain = (typeof DOMAINS)[number];
