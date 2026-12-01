import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { EventHandlers } from "../../api/events";
import type { ItemSummary } from "../../api/generated/model";
import { InboxView } from "./InboxView";

// The one stream belongs to the root route; here a test plays the server's events.
let handlers: EventHandlers = {};
vi.mock("../../api/events", () => ({
  useEventStream: (next: EventHandlers) => {
    handlers = next;
    return { connected: true };
  },
}));

function item(id: number, over: Partial<ItemSummary> = {}): ItemSummary {
  return {
    id,
    title: `Item ${id}`,
    kind: "preprint",
    role: "technology",
    source_key: "arxiv",
    url: `https://example.org/${id}`,
    published_at: "2026-11-27T00:00:00Z",
    first_seen_at: "2026-11-28T09:00:00Z",
    ids: [{ scheme: "arxiv", value: `2611.${id}` }],
    embedded: true,
    screened: false,
    ...over,
  };
}

const SOURCES = {
  sources: [
    { key: "arxiv", name: "arXiv" },
    { key: "hn", name: "Hacker News" },
  ],
  backlog: {},
  governor: {},
};

type Reply = { status?: number; body: unknown };
let replies: (url: URL) => Reply;
let requests: URL[];

function reply(): typeof fetch {
  return vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), "http://localhost");
    requests.push(url);
    const { status = 200, body } = replies(url);
    return new Response(JSON.stringify(body), { status });
  }) as unknown as typeof fetch;
}

function listCalls(): URL[] {
  return requests.filter((url) => url.pathname === "/api/items");
}

function newClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function renderInbox(onOpenItem: (id: number) => void = () => {}, client = newClient()) {
  return render(
    <QueryClientProvider client={client}>
      <InboxView onOpenItem={onOpenItem} />
    </QueryClientProvider>,
  );
}

// jsdom does no layout: give every element a size so the virtualiser renders rows.
beforeAll(() => {
  vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(600);
  vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(800);
});

beforeEach(() => {
  requests = [];
  handlers = {};
  replies = (url) => {
    if (url.pathname === "/api/sources") return { body: SOURCES };
    return { body: { items: [item(30), item(29), item(28)], next_before_id: null } };
  };
  vi.stubGlobal("fetch", reply());
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("InboxView", () => {
  it("lists items and requests the next page with before_id", async () => {
    replies = (url) => {
      if (url.pathname === "/api/sources") return { body: SOURCES };
      if (url.searchParams.get("before_id") === "28") {
        return { body: { items: [item(27), item(26)], next_before_id: null } };
      }
      return { body: { items: [item(30), item(29), item(28)], next_before_id: 28 } };
    };
    renderInbox();

    expect(await screen.findByText("Item 30")).toBeTruthy();
    expect(await screen.findByText("Item 27")).toBeTruthy();
    expect(screen.getByText("Item 28")).toBeTruthy();
    const calls = listCalls();
    expect(calls.map((url) => url.searchParams.get("before_id"))).toEqual([null, "28"]);
    // The last page says there is no more: nothing else is requested.
    await act(async () => {});
    expect(listCalls()).toHaveLength(2);
  });

  it("filters by source and asks the server for that source only", async () => {
    const user = userEvent.setup();
    renderInbox();
    await screen.findByText("Item 30");

    await user.click(screen.getByRole("button", { name: /Source/ }));
    await user.click(await screen.findByRole("option", { name: "Hacker News" }));

    await waitFor(() => {
      expect(listCalls().some((url) => url.searchParams.get("source") === "hn")).toBe(true);
    });
  });

  it("switches to search when text is entered and shows both ranks", async () => {
    replies = (url) => {
      if (url.pathname === "/api/sources") return { body: SOURCES };
      if (url.pathname === "/api/search") {
        return {
          body: {
            hits: [
              {
                item: item(7, { title: "Gaussian splatting" }),
                score: 0.03,
                keyword_rank: 1,
                vector_rank: 4,
              },
              {
                item: item(9, { title: "Other work" }),
                score: 0.01,
                keyword_rank: null,
                vector_rank: 2,
              },
            ],
            vector_used: true,
            note: null,
          },
        };
      }
      return { body: { items: [item(30)], next_before_id: null } };
    };
    const user = userEvent.setup();
    renderInbox();
    await screen.findByText("Item 30");

    await user.type(screen.getByLabelText("Search"), "gaussian");

    expect(await screen.findByText("Gaussian splatting")).toBeTruthy();
    expect(screen.queryByText("Item 30")).toBeNull();
    const headers = screen.getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(headers).toContain("Keyword rank");
    expect(headers).toContain("Vector rank");
    const rows = screen.getAllByRole("row");
    const second = rows.find((row) => row.textContent?.includes("Other work"));
    expect(second?.textContent).toContain("—");
    const search = requests.filter((url) => url.pathname === "/api/search");
    expect(search.at(-1)?.searchParams.get("q")).toBe("gaussian");
    // Search takes only the text and the role: the other filters are not sent, and say so.
    expect(search.at(-1)?.searchParams.has("source")).toBe(false);
    expect(screen.getByText(/source and kind filters are not used/)).toBeTruthy();
  });

  it("says when the vector half of search was not used", async () => {
    replies = (url) => {
      if (url.pathname === "/api/sources") return { body: SOURCES };
      if (url.pathname === "/api/search") {
        return {
          body: {
            hits: [
              { item: item(7, { title: "Match" }), score: 0.1, keyword_rank: 1, vector_rank: null },
            ],
            vector_used: false,
            note: "no embedder: keyword results only",
          },
        };
      }
      return { body: { items: [], next_before_id: null } };
    };
    const user = userEvent.setup();
    renderInbox();
    await user.type(screen.getByLabelText("Search"), "match");

    expect(await screen.findByText("The vector half of the search was not used")).toBeTruthy();
    expect(screen.getByText("no embedder: keyword results only")).toBeTruthy();
  });

  it("shows the note of a search over a partial vector index", async () => {
    replies = (url) => {
      if (url.pathname === "/api/sources") return { body: SOURCES };
      if (url.pathname === "/api/search") {
        return {
          body: {
            hits: [
              { item: item(7, { title: "Match" }), score: 0.1, keyword_rank: 1, vector_rank: 2 },
            ],
            vector_used: true,
            note: "1240 items have no vector yet and can only be found by keywords",
          },
        };
      }
      return { body: { items: [], next_before_id: null } };
    };
    const user = userEvent.setup();
    renderInbox();
    await user.type(screen.getByLabelText("Search"), "match");

    expect(await screen.findByText(/1240 items have no vector yet/)).toBeTruthy();
    expect(screen.queryByText("The vector half of the search was not used")).toBeNull();
  });

  it("shows a new-items counter instead of reordering the list", async () => {
    const user = userEvent.setup();
    renderInbox();
    await screen.findByText("Item 30");
    expect(listCalls()).toHaveLength(1);

    act(() => handlers["items.stored"]?.({ source: "arxiv", count: 5, item_ids: [31] }));
    act(() => handlers["items.stored"]?.({ source: "hn", count: 7, item_ids: [32] }));

    expect(await screen.findByText("12 new")).toBeTruthy();
    // Nothing was requested: the list stays as the reader left it.
    expect(listCalls()).toHaveLength(1);

    replies = (url) => {
      if (url.pathname === "/api/sources") return { body: SOURCES };
      return { body: { items: [item(32), item(31), item(30)], next_before_id: null } };
    };
    await user.click(screen.getByRole("button", { name: "Reload the list" }));

    expect(await screen.findByText("Item 32")).toBeTruthy();
    expect(listCalls()).toHaveLength(2);
    expect(screen.queryByText("12 new")).toBeNull();
  });

  it("opens the trace of the activated row", async () => {
    const onOpenItem = vi.fn();
    const user = userEvent.setup();
    renderInbox(onOpenItem);

    await user.click(await screen.findByText("Item 29"));
    await user.keyboard("{Enter}");

    expect(onOpenItem).toHaveBeenCalledExactlyOnceWith(29);
  });

  it("offers to try again when the list could not be loaded", async () => {
    replies = (url) => {
      if (url.pathname === "/api/sources") return { body: SOURCES };
      return { status: 500, body: { detail: "broken" } };
    };
    const user = userEvent.setup();
    renderInbox();

    expect(await screen.findByText("The list could not be loaded")).toBeTruthy();

    replies = (url) => {
      if (url.pathname === "/api/sources") return { body: SOURCES };
      return { body: { items: [item(30)], next_before_id: null } };
    };
    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByText("Item 30")).toBeTruthy();
    expect(screen.queryByText("The list could not be loaded")).toBeNull();
  });

  it("shows the first page when the table has no height at its first measurement", async () => {
    // The virtualiser's first read of the scroll element can be 0; the rows must still come.
    const height = vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(0);
    try {
      renderInbox();

      expect(await screen.findByText("Item 30")).toBeTruthy();
      expect(screen.queryByText("No items yet")).toBeNull();
    } finally {
      height.mockReturnValue(600);
    }
  });

  it("reads the first page again when the Inbox is opened again", async () => {
    const client = newClient();
    const first = renderInbox(undefined, client);
    await screen.findByText("Item 30");
    first.unmount();
    expect(listCalls()).toHaveLength(1);

    // Items arrived while the Inbox was closed: nobody counted them.
    replies = (url) => {
      if (url.pathname === "/api/sources") return { body: SOURCES };
      return { body: { items: [item(33), item(32), item(30)], next_before_id: null } };
    };
    renderInbox(undefined, client);

    expect(await screen.findByText("Item 33")).toBeTruthy();
    expect(listCalls()).toHaveLength(2);
  });

  it("requests a page that failed once, and again only when asked", async () => {
    replies = (url) => {
      if (url.pathname === "/api/sources") return { body: SOURCES };
      if (url.searchParams.get("before_id") === "28") {
        return { status: 500, body: { detail: "broken" } };
      }
      return { body: { items: [item(30), item(29), item(28)], next_before_id: 28 } };
    };
    const user = userEvent.setup();
    renderInbox();

    expect(await screen.findByText("The list could not be loaded")).toBeTruthy();
    const laterPage = () => listCalls().filter((url) => url.searchParams.get("before_id") === "28");
    // The page after before_id=28 was asked for once; the failure does not start a loop.
    await act(async () => {});
    expect(laterPage()).toHaveLength(1);
    expect(screen.getByText("Item 28")).toBeTruthy();

    replies = (url) => {
      if (url.pathname === "/api/sources") return { body: SOURCES };
      if (url.searchParams.get("before_id") === "28") {
        return { body: { items: [item(27)], next_before_id: null } };
      }
      return { body: { items: [item(30), item(29), item(28)], next_before_id: 28 } };
    };
    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByText("Item 27")).toBeTruthy();
    expect(laterPage()).toHaveLength(2);
    // Only the failed page was fetched again, not the first one.
    expect(listCalls().filter((url) => !url.searchParams.has("before_id"))).toHaveLength(1);
  });
});
