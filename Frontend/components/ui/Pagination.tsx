export function Pagination({
  page,
  hasNext,
  total,
  onChange,
}: {
  page: number;
  hasNext: boolean;
  total: number;
  onChange: (page: number) => void;
}) {
  if (total === 0) return null;
  return (
    <div className="flex items-center justify-center gap-4 py-8 text-[15px]">
      <button
        onClick={() => onChange(page - 1)}
        disabled={page <= 1}
        className="rounded-full border border-neutral-300 dark:border-neutral-700 px-5 py-2 text-neutral-700 dark:text-neutral-300 transition-colors hover:border-black dark:hover:border-white hover:text-black dark:hover:text-white disabled:opacity-30"
      >
        ← Prev
      </button>
      <span className="text-sm uppercase tracking-wider text-neutral-400 dark:text-neutral-500">
        page {page} · {total.toLocaleString()} stories
      </span>
      <button
        onClick={() => onChange(page + 1)}
        disabled={!hasNext}
        className="rounded-full border border-neutral-300 dark:border-neutral-700 px-5 py-2 text-neutral-700 dark:text-neutral-300 transition-colors hover:border-black dark:hover:border-white hover:text-black dark:hover:text-white disabled:opacity-30"
      >
        Next →
      </button>
    </div>
  );
}
