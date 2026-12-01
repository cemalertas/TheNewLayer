import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, render, renderHook, waitFor } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EventStreamProvider, useEventStream } from "./events";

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

function newClient() {
  const client = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) =>
    createElement(
      QueryClientProvider,
      { client },
      createElement(EventStreamProvider, null, children),
    );
  return { client, wrapper };
}

/** A component that registers `handlers` and renders nothing. */
function Probe({ handlers }: { name: string; handlers: Parameters<typeof useEventStream>[0] }) {
  useEventStream(handlers);
  return null;
}

function probe(name: string, handlers: Parameters<typeof useEventStream>[0]) {
  return createElement(Probe, { key: name, name, handlers });
}

/** Renders `children` under one provider; `update` swaps the children. */
function mount(client: QueryClient, children: ReactNode[]) {
  const tree = (nodes: ReactNode[]) =>
    createElement(
      QueryClientProvider,
      { client },
      createElement(EventStreamProvider, null, ...nodes),
    );
  const view = render(tree(children));
  return { update: (nodes: ReactNode[]) => view.rerender(tree(nodes)), unmount: view.unmount };
}

function setup(handlers: Parameters<typeof useEventStream>[0] = {}) {
  const { client, wrapper } = newClient();
  const hook = renderHook(() => useEventStream(handlers), { wrapper });
  const source = FakeEventSource.instances[0];
  if (!source) throw new Error("no EventSource was opened");
  return { client, source, ...hook };
}

/** A page's first read: logs "get" when it starts and answers once `gate.wait` resolves. */
function Report({ log, gate }: { log: string[]; gate: { wait: Promise<void> } }) {
  useQuery({
    queryKey: ["report"],
    queryFn: async () => {
      log.push("get");
      await gate.wait;
      return log.length;
    },
  });
  return null;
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

  it("shares one EventSource between hook users and invalidates once on reset", () => {
    const { client } = newClient();
    const first = vi.fn();
    const second = vi.fn();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    mount(client, [probe("a", { reset: first }), probe("b", { reset: second })]);
    expect(FakeEventSource.instances).toHaveLength(1);

    act(() => FakeEventSource.instances[0]?.emit("reset", "{}"));

    expect(invalidate).toHaveBeenCalledOnce();
    expect(first).toHaveBeenCalledOnce();
    expect(second).toHaveBeenCalledOnce();
  });

  it("does not open another stream when the handlers object changes", () => {
    const client = new QueryClient();
    const older = vi.fn();
    const newer = vi.fn();
    const view = mount(client, [probe("a", { "job.dead": older })]);
    view.update([probe("a", { "job.dead": newer })]);

    expect(FakeEventSource.instances).toHaveLength(1);
    act(() => FakeEventSource.instances[0]?.emit("job.dead", "{}"));
    expect(newer).toHaveBeenCalledOnce();
    expect(older).not.toHaveBeenCalled();
  });

  // Final review finding 21: a run that finished after the first GET but before the server
  // took the stream's starting position left the page stale. The first open refetches.
  it("reads the queries again when the stream first opens after the GET answered", async () => {
    const client = new QueryClient();
    const log: string[] = [];
    mount(client, [createElement(Report, { key: "r", log, gate: { wait: Promise.resolve() } })]);
    await waitFor(() => expect(client.getQueryState(["report"])?.status).toBe("success"));
    const source = FakeEventSource.instances[0];

    act(() => {
      log.push("open");
      source?.onopen?.();
    });

    await waitFor(() => expect(log).toEqual(["get", "open", "get"]));
    act(() => source?.onerror?.());
    act(() => source?.onopen?.()); // a reconnect replays from Last-Event-ID: no new read
    expect(log).toEqual(["get", "open", "get"]);
  });

  it("reads the queries again when the stream opens before the GET answered", async () => {
    const client = new QueryClient();
    const log: string[] = [];
    let release = () => {};
    const gate = { wait: new Promise<void>((done) => (release = done)) };
    mount(client, [createElement(Report, { key: "r", log, gate })]);
    await waitFor(() => expect(log).toEqual(["get"]));
    const source = FakeEventSource.instances[0];

    act(() => {
      log.push("open");
      source?.onopen?.();
    });
    release();

    await waitFor(() => expect(log.lastIndexOf("get")).toBeGreaterThan(log.indexOf("open")));
    await waitFor(() => expect(client.getQueryState(["report"])?.status).toBe("success"));
  });

  it("keeps the stream open for the others when one user unmounts", () => {
    const client = new QueryClient();
    const stays = vi.fn();
    const goes = vi.fn();
    const view = mount(client, [
      probe("stays", { "llm.paused": stays }),
      probe("goes", { "llm.paused": goes }),
    ]);
    view.update([probe("stays", { "llm.paused": stays })]);

    const source = FakeEventSource.instances[0];
    expect(FakeEventSource.instances).toHaveLength(1);
    expect(source?.closed).toBe(false);
    act(() => source?.emit("llm.paused", "{}"));
    expect(stays).toHaveBeenCalledOnce();
    expect(goes).not.toHaveBeenCalled();

    view.unmount();
    expect(source?.closed).toBe(true);
  });
});
