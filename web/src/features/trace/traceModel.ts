import type {
  EvidenceOut,
  IdOut,
  ObservationOut,
  ScreenOut,
  SightingOut,
  TraceEventOut,
  TraceOut,
} from "../../api/generated/model";
import { formatDateTime } from "../format";

const MISSING = "—";
/** A value or a detail longer than this is cut where it is shown. */
const MAX_SHOWN_CHARS = 300;

/** Cuts a long text where it is shown. */
function shorten(text: string): string {
  return text.length > MAX_SHOWN_CHARS ? `${text.slice(0, MAX_SHOWN_CHARS)}…` : text;
}

/** A JSON value as one line of text; a string stays as it is. */
export function showValue(value: unknown): string {
  if (value === null || value === undefined) return MISSING;
  return shorten(typeof value === "string" ? value : JSON.stringify(value));
}

export interface TimelineEntry {
  id: number;
  time: string;
  title: string;
  detail: string | undefined;
}

/** The events oldest first; events at the same instant keep the order they came in. */
export function timelineOf(events: ReadonlyArray<TraceEventOut>): TimelineEntry[] {
  return events
    .map((event, index) => ({ event, index, at: Date.parse(event.at) }))
    .sort((a, b) => {
      const byTime = (Number.isNaN(a.at) ? 0 : a.at) - (Number.isNaN(b.at) ? 0 : b.at);
      return byTime !== 0 ? byTime : a.index - b.index;
    })
    .map(({ event, index }) => {
      const detail = [
        event.channel,
        event.job_id === null ? null : `job ${event.job_id}`,
        event.batch_id === null ? null : `batch ${event.batch_id}`,
        event.detail === null || event.detail === undefined ? null : showValue(event.detail),
      ].filter((part): part is string => part !== null && part !== "");
      return {
        id: index,
        time: formatDateTime(event.at),
        title: `${event.stage}: ${event.event}`,
        detail: detail.length > 0 ? detail.join(" · ") : undefined,
      };
    });
}

/** The ids and the sources that saw the item, as the lines of a `KeyValue`. */
export function identityLines(
  ids: ReadonlyArray<IdOut>,
  sightings: ReadonlyArray<SightingOut>,
): Array<{ label: string; value: string }> {
  const bySchemes = new Map<string, string[]>();
  for (const id of ids) bySchemes.set(id.scheme, [...(bySchemes.get(id.scheme) ?? []), id.value]);
  const seenBy = new Map<string, string>();
  for (const sighting of sightings) {
    if (!seenBy.has(sighting.source_key)) {
      seenBy.set(sighting.source_key, formatDateTime(sighting.first_seen_at));
    }
  }
  return [
    ...[...bySchemes].map(([scheme, values]) => ({ label: scheme, value: values.join(", ") })),
    ...[...seenBy].map(([source, at]) => ({ label: `Seen by ${source}`, value: at })),
  ];
}

export interface BatchPlace {
  /** 1-based, as a person counts. */
  place: number;
  title: string;
  /** The item the trace is about. */
  isThis: boolean;
}

/** The whole batch in batch order: the neighbours and the traced item at its own place. */
export function batchOrder(screen: ScreenOut): BatchPlace[] {
  const { batch } = screen;
  return [
    ...batch.neighbours.map((n) => ({ position: n.position, title: n.title, isThis: false })),
    { position: batch.position, title: "This item", isThis: true },
  ]
    .sort((a, b) => a.position - b.position)
    .map(({ position, title, isThis }) => ({ place: position + 1, title, isThis }));
}

export interface ObservationRow {
  id: number;
  observed: string;
  kind: string;
  source: string;
  value: string;
}

export function observationRows(list: ReadonlyArray<ObservationOut>): ObservationRow[] {
  return list.map((o, id) => ({
    id,
    observed: formatDateTime(o.observed_at),
    kind: o.kind,
    source: o.source_key,
    value: o.value_num !== null ? String(o.value_num) : showValue(o.value),
  }));
}

export interface LinkRow {
  id: number;
  direction: "to" | "from";
  rel: string;
  target: string;
  /** The stored item at the other end, when there is one. */
  itemId: number | null;
  created: string;
}

export function linkRows(trace: TraceOut): LinkRow[] {
  return [
    ...trace.links_out.map((link) => ({
      direction: "to" as const,
      rel: link.rel,
      target: `${link.dst_scheme}:${link.dst_value}`,
      itemId: link.dst_item_id,
      created: link.created_at,
    })),
    ...trace.links_in.map((link) => ({
      direction: "from" as const,
      rel: link.rel,
      target: `item ${link.src_item_id}`,
      itemId: link.src_item_id,
      created: link.created_at,
    })),
  ].map((link, id) => ({ id, ...link, created: formatDateTime(link.created) }));
}

export interface EvidenceRow {
  id: number;
  observed: string;
  kind: string;
  quote: string;
  domain: string;
  quantity: string;
  enteredBy: string;
}

export function evidenceRows(list: ReadonlyArray<EvidenceOut>): EvidenceRow[] {
  return list.map((e, id) => ({
    id,
    observed: formatDateTime(e.observed_at),
    kind: e.kind,
    quote: e.quote,
    domain: e.domain,
    quantity:
      e.quantity_value === null ? MISSING : `${e.quantity_value} ${e.quantity_unit ?? ""}`.trim(),
    enteredBy: e.entered_by,
  }));
}
