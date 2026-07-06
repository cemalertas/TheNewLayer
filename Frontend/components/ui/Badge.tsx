const DOMAIN_COLORS: Record<string, string> = {
  "AI/ML":
    "bg-violet-100 text-violet-700 border-violet-200 dark:bg-violet-500/15 dark:text-violet-300 dark:border-violet-500/30",
  "Software Engineering":
    "bg-sky-100 text-sky-700 border-sky-200 dark:bg-sky-500/15 dark:text-sky-300 dark:border-sky-500/30",
  "Embedded Systems":
    "bg-amber-100 text-amber-700 border-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/30",
  "CS Theory":
    "bg-emerald-100 text-emerald-700 border-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-500/30",
  "Defense Tech":
    "bg-rose-100 text-rose-700 border-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/30",
  "General Tech":
    "bg-neutral-100 text-neutral-600 border-neutral-200 dark:bg-neutral-500/15 dark:text-neutral-300 dark:border-neutral-500/30",
};

const DIFFICULTY_COLORS: Record<string, string> = {
  Low: "bg-emerald-100 text-emerald-700 border-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-500/30",
  Medium:
    "bg-amber-100 text-amber-700 border-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/30",
  High: "bg-rose-100 text-rose-700 border-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/30",
};

export function Badge({
  children,
  className = "",
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium ${className}`}
    >
      {children}
    </span>
  );
}

export function DomainBadge({ domain }: { domain: string | null }) {
  if (!domain) return null;
  const colors = DOMAIN_COLORS[domain] ?? DOMAIN_COLORS["General Tech"];
  return <Badge className={colors}>{domain}</Badge>;
}

export function DifficultyBadge({
  difficulty,
}: {
  difficulty: string | null;
}) {
  if (!difficulty) return null;
  const colors = DIFFICULTY_COLORS[difficulty] ?? DIFFICULTY_COLORS.Medium;
  return <Badge className={colors}>{difficulty}</Badge>;
}

export function TagChip({ tag }: { tag: string }) {
  return (
    <span className="rounded bg-neutral-100 dark:bg-neutral-800 px-2 py-0.5 text-xs text-neutral-600 dark:text-neutral-300">
      {tag}
    </span>
  );
}
