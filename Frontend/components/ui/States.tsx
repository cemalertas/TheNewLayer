export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-3 py-16 text-neutral-500 dark:text-neutral-400">
      <span className="size-4 animate-spin rounded-full border-2 border-neutral-300 dark:border-neutral-700 border-t-black dark:border-t-white" />
      {label}
    </div>
  );
}

/** Pulsing placeholder cards shown while a feed loads. */
export function FeedSkeleton({ count = 6 }: { count?: number }) {
  return (
    <div className="space-y-8">
      {Array.from({ length: count }).map((_, i) => (
        <div key={i} className="animate-pulse border-b border-neutral-200 dark:border-neutral-800 pb-8">
          <div className="h-3 w-40 rounded bg-neutral-200 dark:bg-neutral-700" />
          <div className="mt-3 h-6 w-4/5 rounded bg-neutral-200 dark:bg-neutral-700" />
          <div className="mt-2 h-4 w-full rounded bg-neutral-100 dark:bg-neutral-800" />
          <div className="mt-1 h-4 w-2/3 rounded bg-neutral-100 dark:bg-neutral-800" />
        </div>
      ))}
    </div>
  );
}

export function ErrorState({ error }: { error: unknown }) {
  const message =
    error instanceof Error ? error.message : "Something went wrong";
  return (
    <div className="rounded-md border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/40 px-4 py-6 text-center text-[15px] text-rose-700 dark:text-rose-300">
      {message}
      <div className="mt-1 text-sm text-rose-500 dark:text-rose-400">
        Is the backend running on {process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8008"}?
      </div>
    </div>
  );
}

export function Empty({ message }: { message: string }) {
  return (
    <div className="rounded-md border border-dashed border-neutral-300 dark:border-neutral-700 bg-neutral-50 dark:bg-neutral-900 px-4 py-12 text-center text-[15px] text-neutral-500 dark:text-neutral-400">
      {message}
    </div>
  );
}
