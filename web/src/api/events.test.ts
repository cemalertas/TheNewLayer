import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useEventStream } from "./events";

class FakeEventSource {
  static instances: FakeEventSource[] = [];
  url: string;
  closed = false;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  private listeners = new Map<string, Array<(event: MessageEvent) => void>>();

  constructor(url: string) {
    this.url = url;
    FakeEventSource.instances.push(this);
  }

  addEventListener(type: string, listener: (event: MessageEvent) => void) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }

  removeEventListener(type: string, listener: (event: MessageEvent) => void) {
    this.listeners.set(
      type,
      (this.listeners.get(type) ?? []).filter((l) => l !== listener),
    );
  }

  close() {
    this.closed = true;
  }

  emit(type: string, data: string) {
    for (const listener of this.listeners.get(type) ?? []) {
      listener(new MessageEvent(type, { data }));
    }
  }
}

function setup(handlers: Parameters<typeof useEventStream>[0] = {}) {
  const client = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) =>
    createElement(QueryClientProvider, { client }, children);
  const hook = renderHook(() => useEventStream(handlers), { wrapper });
  const source = FakeEventSource.instances[0];
  if (!source) throw new Error("no EventSource was opened");
  return { client, source, ...hook };
}

describe("useEventStream", () => {
  beforeEach(() => {
    FakeEventSource.instances = [];
    vi.stubGlobal("EventSource", FakeEventSource);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("dispatches events by type", () => {
    const stored = vi.fn();
    const started = vi.fn();
    const { source } = setup({ "items.stored": stored, "source.run.started": started });
    expect(source.url).toBe("/api/events");

    act(() => source.emit("items.stored", JSON.stringify({ source: "hn", count: 3 })));

    expect(stored).toHaveBeenCalledExactlyOnceWith({ source: "hn", count: 3 });
    expect(started).not.toHaveBeenCalled();
  });

  it("invalidates all queries on reset", () => {
    const reset = vi.fn();
    const { client, source } = setup({ reset });
    const invalidate = vi.spyOn(client, "invalidateQueries");

    act(() => source.emit("reset", "{}"));

    expect(invalidate).toHaveBeenCalledExactlyOnceWith();
    expect(reset).toHaveBeenCalledExactlyOnceWith({});
  });

  it("reports connected and disconnected", () => {
    const { result, source, unmount } = setup();
    expect(result.current.connected).toBe(false);

    act(() => source.onopen?.());
    expect(result.current.connected).toBe(true);

    act(() => source.onerror?.());
    expect(result.current.connected).toBe(false);

    unmount();
    expect(source.closed).toBe(true);
  });
});
