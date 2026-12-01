import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  createElement,
  type ReactNode,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";

/** The event types the server sends in step 1. */
export const EVENT_TYPES = [
  "source.run.started",
  "source.run.finished",
  "items.stored",
  "embed.progress",
  "job.dead",
  "llm.paused",
  "reset",
] as const;

export type EventType = (typeof EVENT_TYPES)[number];

export type EventHandlers = Partial<Record<EventType, (data: unknown) => void>>;

export const EVENTS_URL = "/api/events";

type Listener = (type: EventType, data: unknown) => void;

interface EventStreamValue {
  connected: boolean;
  subscribe: (listener: Listener) => () => void;
}

const EventStreamContext = createContext<EventStreamValue | null>(null);

/**
 * Invalidates every query once. A query whose first fetch is still running is not cancelled
 * by an invalidation (it has no data yet), and its answer may predate the stream: it is read
 * again once that fetch has ended.
 */
async function readAgain(queryClient: QueryClient): Promise<void> {
  const busy = new Set(queryClient.getQueryCache().findAll({ fetchStatus: "fetching" }));
  await queryClient.invalidateQueries();
  if (busy.size > 0) await queryClient.invalidateQueries({ predicate: (q) => busy.has(q) });
}

/** The event's `data` is JSON; anything else reaches the handler as the raw string. */
function parse(raw: string): unknown {
  try {
    return JSON.parse(raw);
  } catch {
    return raw;
  }
}

/**
 * Owns the one `EventSource` on `/api/events`, open while it is mounted (the root route renders
 * it). Its first open invalidates every query once, so that an event the server sent between a
 * page's first read and the stream's start is not missed (final review, finding 21). The
 * browser reconnects by itself and resends `Last-Event-ID`, so no event is missed;
 * when the server cannot replay that far it sends `reset`: every query is invalidated once,
 * then the handlers of every `useEventStream` user run. Views do not open a stream of their
 * own: they register handlers through `useEventStream`.
 */
export function EventStreamProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [connected, setConnected] = useState(false);
  const [listeners] = useState(() => new Set<Listener>());
  const [subscribe] = useState(() => (listener: Listener) => {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  });

  useEffect(() => {
    const source = new EventSource(EVENTS_URL);
    let opened = false;
    source.onopen = () => {
      setConnected(true);
      // The first open takes the server's position after the pages' first reads: whatever
      // happened in between is read again once. A reconnect resends Last-Event-ID instead.
      if (!opened) void readAgain(queryClient);
      opened = true;
    };
    source.onerror = () => setConnected(false);

    const attached = EVENT_TYPES.map((type) => {
      const listener = (event: MessageEvent<string>) => {
        const data = parse(event.data);
        if (type === "reset") void queryClient.invalidateQueries();
        for (const notify of listeners) notify(type, data);
      };
      source.addEventListener(type, listener as EventListener);
      return [type, listener] as const;
    });

    return () => {
      for (const [type, listener] of attached) {
        source.removeEventListener(type, listener as EventListener);
      }
      source.close();
      setConnected(false);
    };
  }, [queryClient, listeners]);

  return createElement(EventStreamContext.Provider, { value: { connected, subscribe } }, children);
}

/**
 * Registers `handlers` for the server's events and reports whether the stream is connected.
 * Needs an `EventStreamProvider` above it. A new `handlers` object on every render is fine:
 * the newest one is used and the registration stays.
 */
export function useEventStream(handlers: EventHandlers): { connected: boolean } {
  const stream = useContext(EventStreamContext);
  if (!stream) throw new Error("useEventStream needs an EventStreamProvider above it");
  const { connected, subscribe } = stream;

  const latest = useRef(handlers);
  useEffect(() => {
    latest.current = handlers;
  });

  useEffect(
    () =>
      subscribe((type, data) => {
        latest.current[type]?.(data);
      }),
    [subscribe],
  );

  return { connected };
}
