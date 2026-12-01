import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { TraceOut, WhyNotOut } from "../../api/generated/model";
import { ItemTrace, TraceView } from "./TraceView";
import { WhyNotForm } from "./WhyNotForm";

function trace(over: Partial<TraceOut> = {}): TraceOut {
  return {
    item: {
      id: 12,
      title: "Wake word detection on a tiny chip",
      kind: "preprint",
      role: "technology",
      source_key: "arxiv",
      url: "https://arxiv.org/abs/2611.00012",
      published_at: "2026-11-27T00:00:00Z",
      first_seen_at: "2026-11-28T09:00:00Z",
      ids: [{ scheme: "arxiv", value: "2611.00012" }],
      embedded: true,
      screened: false,
    },
    ids: [
      { scheme: "arxiv", value: "2611.00012" },
      { scheme: "doi", value: "10.48550/arxiv.2611.00012" },
    ],
    sightings: [
      { source_key: "arxiv", first_seen_at: "2026-11-28T09:00:00Z" },
      { source_key: "hf_papers", first_seen_at: "2026-11-29T10:00:00Z" },
    ],
    versions: [],
    observations: [],
    links_out: [],
    links_in: [],
    evidence: [],
    screens: [],
    events: [],
    status: {
      ingested: true,
      embedded: true,
      screened: false,
      shown: false,
      fell_out_at: null,
      explanation:
        "Stored 28 Nov from arXiv. Embedded. Not screened yet: screening starts in step 2.",
    },
    ...over,
  };
}

function screenRow(position: number, neighbours: Array<[number, string, number]>) {
  return {
    verdict: "keep",
    claim: null,
    at: "2026-11-30T08:00:00Z",
    batch: {
      batch_id: 41,
      purpose: "screen",
      backend: "ollama",
      model: "qwen3:8b",
      prompt_version: "screen-v1",
      seed: 7,
      position,
      neighbours: neighbours.map(([item_id, title, pos]) => ({ item_id, title, position: pos })),
    },
  };
}

function renderWithClient(ui: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

/** The panel with this title. */
function panel(title: string): HTMLElement {
  const section = screen.getByRole("heading", { name: title }).closest("section");
  if (!section) throw new Error(`no panel ${title}`);
  return section;
}

// jsdom does no layout: give every element a size so the virtualiser renders rows.
beforeAll(() => {
  vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(600);
  vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(800);
});

let sent: Array<{ path: string; body: unknown }>;
let answer: (path: string, body: unknown) => { status?: number; body: unknown };

beforeEach(() => {
  sent = [];
  answer = () => ({ body: {} });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), "http://localhost").pathname;
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      sent.push({ path, body });
      const { status = 200, body: reply } = answer(path, body);
      return new Response(JSON.stringify(reply), { status });
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("TraceView", () => {
  it("shows the status explanation where there is no screen result", () => {
    render(<TraceView trace={trace()} />);

    const screens = panel("Screens");
    expect(within(screens).getByText(/Not screened yet: screening starts in step 2/)).toBeTruthy();
    expect(within(screens).queryByRole("table")).toBeNull();
  });

  it("shows batch neighbours in batch order", () => {
    // Positions come 0-based from the server and are shown 1-based; this item sits at 1.
    const rows = [
      screenRow(1, [
        [14, "Third in the batch", 2],
        [11, "First in the batch", 0],
        [15, "Fourth in the batch", 3],
      ]),
    ];
    render(<TraceView trace={trace({ screens: rows })} />);

    const text = panel("Screens").textContent ?? "";
    const order = [
      "First in the batch",
      "This item",
      "Third in the batch",
      "Fourth in the batch",
    ].map((title) => text.indexOf(title));
    expect(order.every((at) => at >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
    for (const detail of ["keep", "qwen3:8b", "screen-v1", "41"]) {
      expect(text).toContain(detail);
    }
    // 1-based: the first neighbour is place 1 and this item place 2.
    const screens = within(panel("Screens"));
    expect(screens.getByText("First in the batch").previousElementSibling?.textContent).toBe("1");
    expect(screens.getByText("This item").previousElementSibling?.textContent).toBe("2");
  });

  it("shows the identifiers, then the status, then the events", () => {
    render(<TraceView trace={trace()} />);

    const text = document.body.textContent ?? "";
    const order = ["Identifiers and sources", "Status", "Events", "Screens"].map((heading) =>
      text.indexOf(heading),
    );
    expect(order.every((at) => at >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
  });

  it("lists the events oldest first", () => {
    const events = [
      {
        at: "2026-11-29T10:00:00Z",
        stage: "embed",
        event: "stored",
        channel: null,
        detail: null,
        job_id: 3,
        batch_id: null,
      },
      {
        at: "2026-11-28T09:00:00Z",
        stage: "ingest",
        event: "created",
        channel: "arxiv",
        detail: { run: 4 },
        job_id: null,
        batch_id: null,
      },
    ];
    render(<TraceView trace={trace({ events })} />);

    const text = panel("Events").textContent ?? "";
    expect(text.indexOf("created")).toBeGreaterThanOrEqual(0);
    expect(text.indexOf("created")).toBeLessThan(text.indexOf("stored"));
  });

  it("shows the ids and the sources that saw the item", () => {
    render(<TraceView trace={trace()} />);

    const ids = panel("Identifiers and sources");
    expect(within(ids).getByText("2611.00012")).toBeTruthy();
    expect(within(ids).getByText("10.48550/arxiv.2611.00012")).toBeTruthy();
    expect(within(ids).getByText("Seen by arxiv")).toBeTruthy();
    expect(within(ids).getByText("Seen by hf_papers")).toBeTruthy();
  });
});

describe("ItemTrace", () => {
  it("loads the trace of an item and offers to record a miss for it", async () => {
    answer = (path) => (path === "/api/items/12/trace" ? { body: trace() } : { body: {} });
    renderWithClient(<ItemTrace itemId={12} onOpenItem={() => {}} />);

    expect(await screen.findByText("Wake word detection on a tiny chip")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Record as missed" })).toBeTruthy();
  });

  it("records a miss with an id of the item itself, not the address of its page", async () => {
    // A Hacker News story's own address points at the article it links to.
    const story = trace({
      item: { ...trace().item, url: "https://example.org/the-article", source_key: "hackernews" },
      ids: [
        { scheme: "url", value: "https://example.org/the-article" },
        { scheme: "hn", value: "50710269" },
      ],
    });
    answer = (path) => {
      if (path === "/api/items/12/trace") return { body: story };
      if (path === "/api/missed") return { body: { id: 3 } };
      return { body: {} };
    };
    const user = userEvent.setup();
    renderWithClient(<ItemTrace itemId={12} onOpenItem={() => {}} />);
    await screen.findByText("Wake word detection on a tiny chip");

    await user.type(screen.getByLabelText("Note"), "seen on a mailing list");
    await user.click(screen.getByRole("button", { name: "Record as missed" }));

    await waitFor(() => {
      expect(sent.at(-1)).toEqual({
        path: "/api/missed",
        body: {
          reference: "https://news.ycombinator.com/item?id=50710269",
          note: "seen on a mailing list",
        },
      });
    });
  });

  it("uses a bare arXiv id as the reference of an arXiv item", async () => {
    answer = (path) => {
      if (path === "/api/items/12/trace") return { body: trace() };
      if (path === "/api/missed") return { body: { id: 4 } };
      return { body: {} };
    };
    const user = userEvent.setup();
    renderWithClient(<ItemTrace itemId={12} onOpenItem={() => {}} />);
    await screen.findByText("Wake word detection on a tiny chip");

    await user.click(screen.getByRole("button", { name: "Record as missed" }));

    await waitFor(() => {
      expect(sent.at(-1)).toEqual({
        path: "/api/missed",
        body: { reference: "2611.00012", note: "" },
      });
    });
  });

  it("says when there is no such item", async () => {
    answer = () => ({ status: 404, body: { detail: "no item 99" } });
    renderWithClient(<ItemTrace itemId={99} onOpenItem={() => {}} />);

    expect(await screen.findByText("There is no item 99")).toBeTruthy();
  });
});

describe("WhyNotForm", () => {
  async function ask(reference: string, reply: Partial<WhyNotOut>, onOpenItem = vi.fn()) {
    answer = (path) =>
      path === "/api/why-not"
        ? {
            body: {
              outcome: "not_ingested",
              parsed: [],
              traces: [],
              candidates: [],
              reasons: [],
              mentioned_by: [],
              ...reply,
            },
          }
        : { body: {} };
    const user = userEvent.setup();
    renderWithClient(<WhyNotForm onOpenItem={onOpenItem} />);
    await user.type(screen.getByLabelText("Reference"), reference);
    await user.click(screen.getByRole("button", { name: "Look up" }));
    return { user, onOpenItem };
  }

  it("renders the three why-not outcomes", async () => {
    // found
    await ask("https://arxiv.org/abs/2611.00012", {
      outcome: "found",
      parsed: [{ scheme: "arxiv", value: "2611.00012" }],
      traces: [trace()],
    });
    expect(await screen.findByText("Wake word detection on a tiny chip")).toBeTruthy();
    expect(screen.getAllByText(/screening starts in step 2/).length).toBeGreaterThan(0);
    expect(sent.at(-1)).toEqual({
      path: "/api/why-not",
      body: { reference: "https://arxiv.org/abs/2611.00012" },
    });
  });

  it("lists candidates to choose from", async () => {
    const { user, onOpenItem } = await ask("wake word", {
      outcome: "candidates",
      candidates: [
        { item_id: 5, title: "Candidate five" },
        { item_id: 6, title: "Candidate six" },
      ],
    });

    await user.click(await screen.findByText("Candidate six"));
    await user.keyboard("{Enter}");

    expect(onOpenItem).toHaveBeenCalledExactlyOnceWith(6);
  });

  it("lists the reasons of a reference that was not ingested", async () => {
    await ask("https://openreview.net/forum?id=abc123", {
      outcome: "not_ingested",
      parsed: [{ scheme: "openreview", value: "abc123" }],
      reasons: ["No source covers openreview.", "Source arxiv: no successful run in that week."],
      mentioned_by: [{ item_id: 3, title: "A paper that cites it" }],
    });

    const items = await screen.findAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual([
      "No source covers openreview.",
      "Source arxiv: no successful run in that week.",
    ]);
    expect(screen.getByText("A paper that cites it")).toBeTruthy();
  });

  it("records a missed item with its note", async () => {
    const { user } = await ask("https://openreview.net/forum?id=abc123", {
      outcome: "not_ingested",
      reasons: ["No source covers openreview."],
    });
    await screen.findByText("No source covers openreview.");
    answer = (path) => (path === "/api/missed" ? { body: { id: 17 } } : { body: {} });

    await user.type(screen.getByLabelText("Note"), "Met it on a mailing list first");
    await user.click(screen.getByRole("button", { name: "Record as missed" }));

    await waitFor(() => {
      expect(sent.at(-1)).toEqual({
        path: "/api/missed",
        body: {
          reference: "https://openreview.net/forum?id=abc123",
          note: "Met it on a mailing list first",
        },
      });
    });
    expect(await screen.findByText(/Recorded as missed/)).toBeTruthy();
  });

  it("offers to record a miss for a found item as well", async () => {
    await ask("2611.00012", { outcome: "found", traces: [trace()] });

    await screen.findByText("Wake word detection on a tiny chip");
    expect(screen.getByRole("button", { name: "Record as missed" })).toBeTruthy();
    expect(screen.getByLabelText("Note")).toBeTruthy();
  });

  it("says when the server did not accept the reference", async () => {
    answer = () => ({ status: 422, body: { detail: [] } });
    const user = userEvent.setup();
    renderWithClient(<WhyNotForm onOpenItem={() => {}} />);
    await user.type(screen.getByLabelText("Reference"), "x");
    await user.click(screen.getByRole("button", { name: "Look up" }));

    expect(await screen.findByText("The reference could not be looked up")).toBeTruthy();
  });
});
