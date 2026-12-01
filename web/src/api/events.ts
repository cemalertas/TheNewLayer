import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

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

/** The event's `data` is JSON; anything else reaches the handler as the raw string. */
function parse(raw: string): unknown {
  try {
    return JSON.parse(raw);
  } catch {
    return raw;
  }
}

/**
 * Listens to the server's event stream on `/api/events`: one `EventSource`, open while the
 * component is mounted. The browser reconnects by itself and resends `Last-Event-ID`, so no
 * event is missed; when the server cannot replay that far it sends `reset`, and then every
 * query is invalidated and fetched again (the handler for `reset` runs after that).
 */
export function useEventStream(handlers: EventHandlers): { connected: boolean } {
  const queryClient = useQueryClient();
  const [connected, setConnected] = useState(false);

  // The newest handlers, read when an event arrives, so the stream is not reopened when a
  // view passes new function objects.
  const latest = useRef(handlers);
  useEffect(() => {
    latest.current = handlers;
  });

  useEffect(() => {
    const source = new EventSource(EVENTS_URL);
    source.onopen = () => setConnected(true);
    source.onerror = () => setConnected(false);

    const listeners = EVENT_TYPES.map((type) => {
      const listener = (event: MessageEvent<string>) => {
        const data = parse(event.data);
        if (type === "reset") void queryClient.invalidateQueries();
        latest.current[type]?.(data);
      };
      source.addEventListener(type, listener as EventListener);
      return [type, listener] as const;
    });

    return () => {
      for (const [type, listener] of listeners) {
        source.removeEventListener(type, listener as EventListener);
      }
      source.close();
      setConnected(false);
    };
  }, [queryClient]);

  return { connected };
}
