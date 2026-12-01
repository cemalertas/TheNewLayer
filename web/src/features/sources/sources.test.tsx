import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { EventHandlers } from "../../api/events";
import type {
  BackendOut,
  BacklogOut,
  RunOut,
  SourceOut,
  SourcesOut,
} from "../../api/generated/model";
import { SourcesView } from "./SourcesView";

let handlers: EventHandlers = {};
vi.mock("../../api/events", () => ({
  useEventStream: (next: EventHandlers) => {
    handlers = next;
    return { connected: true };
  },
}));

function run(over: Partial<RunOut> = {}): RunOut {
  return {
    id: 1,
    started_at: "2026-11-30T08:00:00Z",
    finished_at: "2026-11-30T08:01:00Z",
    outcome: "ok",
    complete: true,
    pages: 2,
    items_new: 5,
    items_seen_again: 3,
    versions: 1,
    rejected: 0,
    error: null,
    ...over,
  };
}

function source(key: string, over: Partial<SourceOut> = {}): SourceOut {
  return {
    key,
    name: key.toUpperCase(),
    role: "technology",
    connector: key,
    state: "active",
    state_reason: null,
    owner_state: null,
    note: "",
    interval_s: 3600,
    next_run_at: "2026-11-30T10:00:00Z",
    last_success_at: "2026-11-30T08:01:00Z",
    last_error: null,
    last_error_at: null,
    failure_streak: 0,
    items_total: 120,
    items_24h: 7,
    rejected_unresolved: 0,
    last_run: run(),
    coverage_gaps: [],
    ...over,
  };
}

function backend(over: Partial<BackendOut> = {}): BackendOut {
  return {
    backend: "claude",
    enabled: true,
    scheduled_allowed: true,
    calls_today: 2,
    items_today: 10,
    daily_calls: 20,
    daily_items: 100,
    hours: null,
    paused_until: null,
    manual_resume: false,
    reason: null,
    ...over,
  };
}

function backlog(over: Partial<BacklogOut> = {}): BacklogOut {
  return { queue: {}, dead_jobs: [], unembedded: 0, unscreened: 0, ...over };
}

function report(over: Partial<SourcesOut> = {}): SourcesOut {
  return {
    sources: [source("arxiv"), source("hn", { role: "problem", name: "Hacker News" })],
    backlog: backlog(),
    governor: { backends: [backend()] },
    ...over,
  };
}

type Reply = { status?: number; body: unknown };
let replies: (url: URL, method: string) => Reply;
let requests: Array<{ url: URL; method: string; body: string | null }>;

function fakeFetch(): typeof fetch {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const method = init?.method ?? "GET";
    requests.push({ url, method, body: typeof init?.body === "string" ? init.body : null });
    const { status = 200, body } = replies(url, method);
    return new Response(JSON.stringify(body), { status });
  }) as unknown as typeof fetch;
}

function renderSources() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <SourcesView />
    </QueryClientProvider>,
  );
}

function row(name: string): HTMLElement {
  const cell = screen.getByRole("rowheader", { name });
  const found = cell.closest("[role=row]");
  if (!(found instanceof HTMLElement)) throw new Error(`no row for ${name}`);
  return found;
}

beforeAll(() => {
  vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(600);
  vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(800);
});

beforeEach(() => {
  requests = [];
  handlers = {};
  replies = () => ({ body: report() });
  vi.stubGlobal("fetch", fakeFetch());
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SourcesView", () => {
  it("groups sources by role and shows counts per connector", async () => {
    renderSources();

    await screen.findByRole("grid", { name: "technology sources" });
    expect(screen.getByRole("grid", { name: "problem sources" })).toBeTruthy();
    const arxiv = within(row("ARXIV"));
    expect(arxiv.getByText("active")).toBeTruthy();
    expect(arxiv.getByText("120")).toBeTruthy();
    expect(arxiv.getByText("7")).toBeTruthy();
    expect(
      arxiv.getByText(/ok: 5 new, 3 seen again, 1 versions, 0 rejected, 2 pages/),
    ).toBeTruthy();
    // The role table holds only its own sources.
    const technology = within(screen.getByRole("grid", { name: "technology sources" }));
    expect(technology.queryByText("Hacker News")).toBeNull();
  });

  it("shows blocked and planned sources with their reason and a disabled Run now", async () => {
    replies = () => ({
      body: report({
        sources: [
          source("hn", {
            name: "Hacker News",
            state: "blocked",
            state_reason: "robots.txt forbids the API",
            last_run: null,
          }),
          source("reddit", {
            name: "Reddit",
            state: "planned",
            state_reason: "connector not built",
            last_run: null,
          }),
        ],
      }),
    });
    renderSources();

    const blocked = within(await waitFor(() => row("Hacker News")));
    expect(blocked.getByText("blocked")).toBeTruthy();
    expect(blocked.getByText("robots.txt forbids the API")).toBeTruthy();
    const planned = within(row("Reddit"));
    expect(planned.getByText("planned")).toBeTruthy();
    expect(planned.getByText("connector not built")).toBeTruthy();
    for (const name of ["Run Hacker News now", "Run Reddit now"]) {
      const button = screen.getByRole("button", { name });
      expect(button.hasAttribute("disabled")).toBe(true);
    }
    expect(screen.queryByRole("button", { name: /Pause/ })).toBeNull();
  });

  it("marks a source failing after three failures without hiding it", async () => {
    replies = () => ({
      body: report({
        sources: [
          source("arxiv", { failure_streak: 3, last_error: "HTTP 503 from export.arxiv.org" }),
          source("hf", { name: "HF", failure_streak: 2 }),
        ],
      }),
    });
    renderSources();

    const failing = within(await waitFor(() => row("ARXIV")));
    expect(failing.getByText("failing")).toBeTruthy();
    expect(failing.getByText("HTTP 503 from export.arxiv.org")).toBeTruthy();
    expect(failing.getByText("120")).toBeTruthy();
    expect(within(row("HF")).getByText("active")).toBeTruthy();
  });

  it("shows the reason of the last run, such as a warning or a deferral", async () => {
    // Final review finding 18: a partial run said nothing of the 404 or the deferral.
    const reason = "budget: retry in 600 s; repository acme/gone: HTTP 404";
    replies = () => ({
      body: report({
        sources: [
          source("github", {
            last_run: run({ outcome: "partial", complete: false, error: reason }),
          }),
          source("hn", { role: "problem", name: "Hacker News" }),
        ],
      }),
    });
    renderSources();

    const partial = within(await waitFor(() => row("GITHUB")));
    expect(partial.getByText(reason)).toBeTruthy();
  });

  it("updates a row when a run finishes over SSE", async () => {
    let finished = false;
    replies = (url) => {
      if (url.pathname !== "/api/sources") return { body: {} };
      return {
        body: report({
          sources: [
            source("arxiv", {
              items_total: finished ? 130 : 120,
              last_run: run({ items_new: finished ? 10 : 5 }),
            }),
          ],
        }),
      };
    };
    renderSources();
    const before = within(await waitFor(() => row("ARXIV")));
    expect(before.getByText("120")).toBeTruthy();

    act(() => handlers["source.run.started"]?.({ source: "arxiv", run_id: 2 }));
    expect(within(row("ARXIV")).getByText("running")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Run ARXIV now" }).hasAttribute("disabled")).toBe(
      true,
    );

    finished = true;
    act(() => handlers["source.run.finished"]?.({ source: "arxiv", run_id: 2, outcome: "ok" }));

    await waitFor(() => expect(within(row("ARXIV")).getByText("130")).toBeTruthy());
    const after = within(row("ARXIV"));
    expect(after.getByText("active")).toBeTruthy();
    expect(after.getByText(/ok: 10 new/)).toBeTruthy();
  });

  it("queues a run and reports a refusal", async () => {
    const user = userEvent.setup();
    replies = (url, method) => {
      if (method === "POST" && url.pathname === "/api/sources/arxiv/run") {
        return { status: 202, body: { job_id: 9, already_active: false } };
      }
      return { body: report({ sources: [source("arxiv")] }) };
    };
    renderSources();
    await waitFor(() => row("ARXIV"));

    await user.click(screen.getByRole("button", { name: "Run ARXIV now" }));
    expect(await screen.findByText("Run of arxiv queued (job 9).")).toBeTruthy();
    const posts = requests.filter((r) => r.method === "POST");
    expect(posts.map((r) => r.url.pathname)).toEqual(["/api/sources/arxiv/run"]);
    expect(posts[0]?.body).toBeNull();

    replies = (_url, method) => {
      if (method === "POST") return { status: 409, body: { detail: "arxiv is paused" } };
      return { body: report({ sources: [source("arxiv")] }) };
    };
    await user.click(screen.getByRole("button", { name: "Run ARXIV now" }));
    expect(await screen.findByText("arxiv is paused")).toBeTruthy();
  });

  it("pauses and resumes a source", async () => {
    const user = userEvent.setup();
    let paused = false;
    replies = (url, method) => {
      if (method === "POST" && url.pathname === "/api/sources/arxiv/state") {
        paused = !paused;
        return { body: source("arxiv") };
      }
      return {
        body: report({
          sources: [source("arxiv", paused ? { state: "paused", owner_state: "paused" } : {})],
        }),
      };
    };
    renderSources();
    await waitFor(() => row("ARXIV"));

    await user.click(screen.getByRole("button", { name: "Pause ARXIV" }));
    await user.click(await screen.findByRole("button", { name: "Resume ARXIV" }));

    await screen.findByRole("button", { name: "Pause ARXIV" });
    const posts = requests.filter((r) => r.method === "POST");
    expect(posts.map((r) => r.url.pathname)).toEqual([
      "/api/sources/arxiv/state",
      "/api/sources/arxiv/state",
    ]);
    expect(posts.map((r) => JSON.parse(r.body ?? "null"))).toEqual([
      { state: "paused" },
      { state: "active" },
    ]);
  });

  it("lists dead jobs with their error", async () => {
    replies = () => ({
      body: report({
        backlog: backlog({
          queue: { "source.fetch": { queued: 2, dead: 1 } },
          dead_jobs: [
            {
              id: 41,
              kind: "embed",
              attempts: 5,
              last_error: "model file missing",
              finished_at: null,
            },
          ],
        }),
      }),
    });
    renderSources();

    expect(await screen.findByText(/#41 embed, 5 attempts: model file missing/)).toBeTruthy();
    expect(screen.getByText("queued 2, dead 1")).toBeTruthy();
  });

  it("shows the unembedded and unscreened backlog", async () => {
    replies = () => ({ body: report({ backlog: backlog({ unembedded: 314, unscreened: 271 }) }) });
    renderSources();

    expect(await screen.findByText("314")).toBeTruthy();
    expect(screen.getByText("Items without a vector")).toBeTruthy();
    expect(screen.getByText("271")).toBeTruthy();
    expect(screen.getByText("Items not screened")).toBeTruthy();
  });

  it("shows coverage gaps of a source", async () => {
    replies = () => ({
      body: report({
        sources: [
          source("arxiv", {
            coverage_gaps: [{ start: "2026-11-01T00:00:00Z", end: "2026-11-03T00:00:00Z" }],
          }),
        ],
      }),
    });
    renderSources();

    const panel = await screen.findByText("Coverage gaps");
    expect(panel).toBeTruthy();
    expect(await screen.findByText(/2026-11-0[1-3] \d\d:00 to 2026-11-0[2-3]/)).toBeTruthy();
  });

  it("shows that Claude is closed until billing is confirmed", async () => {
    replies = () => ({
      body: report({
        governor: {
          backends: [
            backend({
              enabled: false,
              reason: "the owner has not confirmed how the reported cost is billed",
            }),
          ],
        },
      }),
    });
    renderSources();

    expect(await screen.findByText("claude is closed")).toBeTruthy();
    expect(
      screen.getByText("the owner has not confirmed how the reported cost is billed"),
    ).toBeTruthy();
    expect(screen.getByText("closed")).toBeTruthy();
    expect(screen.getByText("2 of 20 calls today")).toBeTruthy();
  });

  it("resumes a paused backend", async () => {
    const user = userEvent.setup();
    let paused = true;
    replies = (url, method) => {
      if (method === "POST" && url.pathname === "/api/llm/claude/resume") {
        paused = false;
        return { body: { backends: [backend()] } };
      }
      return {
        body: report({
          governor: {
            backends: [
              paused ? backend({ manual_resume: true, reason: "rate limited" }) : backend(),
            ],
          },
        }),
      };
    };
    renderSources();

    await user.click(await screen.findByRole("button", { name: "Resume claude" }));

    await waitFor(() => expect(screen.queryByRole("button", { name: "Resume claude" })).toBeNull());
    expect(screen.getByText("open")).toBeTruthy();
  });

  it("says so when the run is already queued or running", async () => {
    const user = userEvent.setup();
    replies = (url, method) => {
      if (method === "POST" && url.pathname === "/api/sources/arxiv/run") {
        return { status: 202, body: { job_id: 12, already_active: true } };
      }
      return { body: report({ sources: [source("arxiv")] }) };
    };
    renderSources();
    await waitFor(() => row("ARXIV"));

    await user.click(screen.getByRole("button", { name: "Run ARXIV now" }));

    expect(await screen.findByText("arxiv is already queued or running (job 12).")).toBeTruthy();
  });

  it("reads the report again on job.dead and llm.paused", async () => {
    let dead = false;
    let paused = false;
    replies = () => ({
      body: report({
        backlog: backlog({
          dead_jobs: dead
            ? [{ id: 8, kind: "embed", attempts: 3, last_error: "boom", finished_at: null }]
            : [],
        }),
        governor: { backends: [paused ? backend({ manual_resume: true }) : backend()] },
      }),
    });
    renderSources();
    await screen.findByText("No dead jobs.");

    dead = true;
    act(() => handlers["job.dead"]?.({ job_id: 8 }));
    expect(await screen.findByText(/#8 embed, 3 attempts: boom/)).toBeTruthy();

    paused = true;
    act(() => handlers["llm.paused"]?.({ backend: "claude" }));
    expect(await screen.findByRole("button", { name: "Resume claude" })).toBeTruthy();
  });

  it("reads the report again and forgets running sources on reset", async () => {
    let total = 120;
    replies = () => ({ body: report({ sources: [source("arxiv", { items_total: total })] }) });
    renderSources();
    await waitFor(() => row("ARXIV"));
    act(() => handlers["source.run.started"]?.({ source: "arxiv", run_id: 2 }));
    expect(within(row("ARXIV")).getByText("running")).toBeTruthy();
    const before = requests.filter((r) => r.url.pathname === "/api/sources").length;

    total = 140;
    act(() => handlers.reset?.(null));

    await waitFor(() => expect(within(row("ARXIV")).getByText("140")).toBeTruthy());
    expect(within(row("ARXIV")).queryByText("running")).toBeNull();
    expect(requests.filter((r) => r.url.pathname === "/api/sources").length).toBeGreaterThan(
      before,
    );
  });

  it("shows a failed load and loads again on retry", async () => {
    const user = userEvent.setup();
    let failing = true;
    replies = () => (failing ? { status: 500, body: { detail: "down" } } : { body: report() });
    renderSources();

    expect(await screen.findByText("The sources could not be loaded")).toBeTruthy();
    failing = false;
    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("grid", { name: "technology sources" })).toBeTruthy();
  });

  it("reports a thrown network error on run", async () => {
    const user = userEvent.setup();
    renderSources();
    await waitFor(() => row("ARXIV"));
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        if (init?.method === "POST") throw new TypeError("network down");
        return fakeFetch()(input, init);
      }),
    );

    await user.click(screen.getByRole("button", { name: "Run ARXIV now" }));

    expect(await screen.findByText("The server did not answer for arxiv.")).toBeTruthy();
  });

  it("shows the refusal when pausing a source answers 409", async () => {
    const user = userEvent.setup();
    replies = (_url, method) =>
      method === "POST"
        ? { status: 409, body: { detail: "arxiv is blocked: HTTP 403" } }
        : { body: report({ sources: [source("arxiv")] }) };
    renderSources();
    await waitFor(() => row("ARXIV"));

    await user.click(screen.getByRole("button", { name: "Pause ARXIV" }));

    expect(await screen.findByText("arxiv is blocked: HTTP 403")).toBeTruthy();
  });

  it("shows the refusal when resuming a backend answers 404", async () => {
    const user = userEvent.setup();
    replies = (_url, method) =>
      method === "POST"
        ? { status: 404, body: { detail: "no backend claude" } }
        : { body: report({ governor: { backends: [backend({ manual_resume: true })] } }) };
    renderSources();

    await user.click(await screen.findByRole("button", { name: "Resume claude" }));

    expect(await screen.findByText("no backend claude")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Resume claude" })).toBeTruthy();
  });
});
