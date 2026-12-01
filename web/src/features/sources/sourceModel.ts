import type { BackendOut, SourceOut } from "../../api/generated/model";
import type { Tone } from "../../design/ui";

/** Consecutive failures from which a source shows as failing. */
export const FAILING_STREAK = 3;

const RUNNABLE = ["active", "trial"];

/** Role headings, in the order the screen shows them; any other role follows. */
const ROLE_ORDER = ["technology", "problem"];

export interface StateLabel {
  label: string;
  tone: Tone;
}

export function isRunnable(source: SourceOut): boolean {
  return RUNNABLE.includes(source.state);
}

export function isFailing(source: SourceOut): boolean {
  return isRunnable(source) && source.failure_streak >= FAILING_STREAK;
}

export function isRunning(source: SourceOut, running: ReadonlySet<string>): boolean {
  return running.has(source.key) || source.last_run?.outcome === "running";
}

/** What the state badge says. A running source says so; a failing one is not hidden. */
export function stateLabel(source: SourceOut, running: boolean): StateLabel {
  if (running) return { label: "running", tone: "info" };
  if (isFailing(source)) return { label: "failing", tone: "danger" };
  switch (source.state) {
    case "active":
      return { label: "active", tone: "ok" };
    case "trial":
      return { label: "trial", tone: "info" };
    case "paused":
      return { label: "paused", tone: "neutral" };
    case "planned":
      return { label: "planned", tone: "neutral" };
    case "needs_key":
      return { label: "needs key", tone: "warn" };
    case "needs_contact":
      return { label: "needs contact", tone: "warn" };
    case "blocked":
      return { label: "blocked", tone: "danger" };
    default:
      return { label: source.state.replace(/_/g, " "), tone: "neutral" };
  }
}

export function canPause(source: SourceOut): boolean {
  return isRunnable(source);
}

export function canResume(source: SourceOut): boolean {
  return source.state === "paused" && source.owner_state === "paused";
}

/**
 * The reason of a source that does not run, the reason its last run gave (warnings of a
 * partial run, a deferral, a page cap), then its last error when that says something else,
 * as one text.
 */
export function detailText(source: SourceOut): string {
  const parts: string[] = [];
  if (!isRunnable(source) && source.state_reason) parts.push(source.state_reason);
  const runError = source.last_run?.outcome === "running" ? null : source.last_run?.error;
  if (runError) parts.push(runError);
  if (source.last_error && source.last_error !== runError) parts.push(source.last_error);
  return parts.join(" · ");
}

/** The counts of the last run on one line. */
export function runSummary(source: SourceOut): string {
  const run = source.last_run;
  if (run === null) return "never run";
  if (run.outcome === "running") return "running";
  const incomplete = run.complete === false ? " (incomplete)" : "";
  return (
    `${run.outcome}${incomplete}: ${run.items_new} new, ${run.items_seen_again} seen again, ` +
    `${run.versions} versions, ${run.rejected} rejected, ${run.pages} pages`
  );
}

/** The sources grouped by role, in a fixed order, each group keeping the server's order. */
export function groupByRole(sources: ReadonlyArray<SourceOut>): Array<[string, SourceOut[]]> {
  const groups = new Map<string, SourceOut[]>();
  for (const source of sources) {
    const list = groups.get(source.role) ?? [];
    list.push(source);
    groups.set(source.role, list);
  }
  const rank = (role: string) => {
    const at = ROLE_ORDER.indexOf(role);
    return at === -1 ? ROLE_ORDER.length : at;
  };
  return [...groups.entries()].sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0]));
}

/** "3 of 10 calls today", or "3 calls today, no cap". */
export function against(used: number, cap: number | null, noun: string): string {
  return cap === null ? `${used} ${noun} today, no cap` : `${used} of ${cap} ${noun} today`;
}

/** A backend that is paused waits for the owner (or a reset time); `reason` says why. */
export function backendNeedsResume(backend: BackendOut): boolean {
  return backend.paused_until !== null || backend.manual_resume;
}

export function backendTone(backend: BackendOut): Tone {
  return !backend.enabled || backendNeedsResume(backend) ? "warn" : "ok";
}
