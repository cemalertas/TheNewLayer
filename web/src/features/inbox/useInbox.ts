import { useQueries, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useEventStream } from "../../api/events";
import {
  getListItemsQueryKey,
  getListItemsQueryOptions,
  getSearchItemsQueryKey,
  useListSources,
  useSearchItems,
} from "../../api/generated";
import type {
  ItemPage,
  ItemSummary,
  ListItemsParams,
  SearchHitOut,
  SearchOut,
} from "../../api/generated/model";

/** Items per page of the list. */
export const PAGE_SIZE = 50;
/** Hits one search returns. */
export const SEARCH_LIMIT = 50;
/** How long the text box rests before a search starts. */
const SEARCH_DELAY_MS = 300;
/** The longest text the search accepts. */
const MAX_QUERY_CHARS = 500;

export type RoleChoice = "all" | "technology" | "problem";

export interface InboxFilters {
  role: RoleChoice;
  source: string | null;
  kind: string | null;
  text: string;
}

const NO_FILTERS: InboxFilters = { role: "all", source: null, kind: null, text: "" };

/** One line of the table: an item, and how a search ranked it (`null` outside a search). */
export interface InboxRow {
  item: ItemSummary;
  hit: SearchHitOut | null;
}

/** `value`, but only after it has stayed the same for `delay` milliseconds. */
function useRested<T>(value: T, delay: number): T {
  const [rested, setRested] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setRested(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return rested;
}

/** How many items an `items.stored` event announces. */
function storedCount(data: unknown): number {
  if (typeof data !== "object" || data === null) return 0;
  const count = (data as { count?: unknown }).count;
  return typeof count === "number" && count > 0 ? count : 0;
}

/**
 * The state of the Inbox: the filters, the pages loaded so far (or the hits of a search), and
 * the counter of items that arrived since. Nothing reloads by itself, so the list never moves
 * under the reader: new items only raise the counter until `reload` is called.
 */
export function useInbox() {
  const queryClient = useQueryClient();
  const [filters, setFilters] = useState<InboxFilters>(NO_FILTERS);
  // The `before_id` of every page after the first.
  const [cursors, setCursors] = useState<number[]>([]);
  const [arrived, setArrived] = useState(0);

  const searching = filters.text.trim() !== "";
  const typed = filters.text.trim().slice(0, MAX_QUERY_CHARS);
  const rested = useRested(typed, SEARCH_DELAY_MS);
  // Clearing the box returns to the list at once; typing waits for a pause.
  const query = typed === "" ? "" : rested;
  const role = filters.role === "all" ? undefined : filters.role;

  useEventStream({
    "items.stored": (data) => {
      const count = storedCount(data);
      if (count > 0) setArrived((n) => n + count);
    },
  });

  const base: ListItemsParams = {
    limit: PAGE_SIZE,
    ...(role ? { role } : {}),
    ...(filters.source ? { source: filters.source } : {}),
    ...(filters.kind ? { kind: filters.kind } : {}),
  };
  const pages = useQueries({
    queries: [undefined, ...cursors].map((cursor) => ({
      ...getListItemsQueryOptions(cursor === undefined ? base : { ...base, before_id: cursor }),
      enabled: !searching,
      staleTime: Number.POSITIVE_INFINITY,
      refetchOnWindowFocus: false,
      // The first page is read again each time the Inbox opens: events are only counted while
      // it is open, so a cached first page may be missing what arrived meanwhile. Later pages
      // hold older items and a cursor names them exactly, so the cache is right for them.
      refetchOnMount: cursor === undefined ? ("always" as const) : true,
    })),
  });
  const search = useSearchItems(
    { q: query, ...(role ? { role } : {}), limit: SEARCH_LIMIT },
    {
      query: {
        enabled: searching && query !== "",
        staleTime: Number.POSITIVE_INFINITY,
        refetchOnWindowFocus: false,
      },
    },
  );
  const sources = useListSources();

  const loaded: Array<ItemPage | null> = pages.map((page) =>
    page.data?.status === 200 ? page.data.data : null,
  );
  const nextBeforeId = loaded.at(-1)?.next_before_id ?? null;
  const found: SearchOut | null = search.data?.status === 200 ? search.data.data : null;

  const rows: InboxRow[] = searching
    ? (found?.hits ?? []).map((hit) => ({ item: hit.item, hit }))
    : loaded.flatMap((page) => (page?.items ?? []).map((item) => ({ item, hit: null })));

  const failed = searching
    ? search.isError || (search.data !== undefined && search.data.status !== 200)
    : pages.some((page) => page.isError || (page.data !== undefined && page.data.status !== 200));
  const loading = searching ? query === "" || search.isPending : (pages[0]?.isPending ?? true);

  function update(patch: Partial<InboxFilters>) {
    setFilters((current) => ({ ...current, ...patch }));
    setCursors([]);
  }

  function reload() {
    setCursors([]);
    setArrived(0);
    void queryClient.invalidateQueries({ queryKey: getListItemsQueryKey() });
    void queryClient.invalidateQueries({ queryKey: [getSearchItemsQueryKey()[0]] });
  }

  function retry() {
    if (searching) {
      void search.refetch();
      return;
    }
    for (const page of pages) {
      if (page.isError || (page.data !== undefined && page.data.status !== 200)) {
        void page.refetch();
      }
    }
  }

  function loadMore() {
    if (nextBeforeId === null) return;
    setCursors((current) =>
      current.at(-1) === nextBeforeId ? current : [...current, nextBeforeId],
    );
  }

  const sourceList = sources.data?.status === 200 ? sources.data.data.sources : [];

  return {
    filters,
    update,
    searching,
    rows,
    loading,
    failed,
    retry,
    /** Set only while a further page exists and the last one has arrived. */
    loadMore: !searching && nextBeforeId !== null ? loadMore : undefined,
    arrived,
    reload,
    vectorUsed: found?.vector_used ?? true,
    note: found?.note ?? null,
    sourceOptions: sourceList.map((source) => ({ id: source.key, label: source.name })),
  };
}
