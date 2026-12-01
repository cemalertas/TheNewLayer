import type { ReactNode } from "react";
import { useGetItemTrace } from "../../api/generated";
import type { ScreenOut, TraceOut } from "../../api/generated/model";
import {
  Badge,
  type Column,
  DataTable,
  ExternalLink,
  Inline,
  KeyValue,
  Notice,
  Panel,
  Stack,
  Text,
  Timeline,
} from "../../design/ui";
import { formatDate, formatDateTime } from "../format";
import { MissedForm } from "./MissedForm";
import {
  batchOrder,
  type EvidenceRow,
  evidenceRows,
  identityLines,
  type LinkRow,
  linkRows,
  type ObservationRow,
  observationRows,
  ownReference,
  timelineOf,
} from "./traceModel";

const OBSERVATION_COLUMNS: Column<ObservationRow>[] = [
  { key: "observed", header: "Observed", cell: (row) => row.observed },
  { key: "kind", header: "Kind", cell: (row) => row.kind, isRowHeader: true },
  { key: "source", header: "Source", cell: (row) => row.source },
  { key: "value", header: "Value", width: "wide", cell: (row) => row.value },
];

const EVIDENCE_COLUMNS: Column<EvidenceRow>[] = [
  { key: "observed", header: "Observed", cell: (row) => row.observed },
  { key: "kind", header: "Kind", cell: (row) => row.kind, isRowHeader: true },
  { key: "quote", header: "Quote", width: "wide", cell: (row) => row.quote },
  { key: "domain", header: "Domain", cell: (row) => row.domain },
  { key: "quantity", header: "Quantity", cell: (row) => row.quantity },
  { key: "entered_by", header: "Entered by", cell: (row) => row.enteredBy },
];

/** A table inside a panel, for the records of one kind. */
function RecordsPanel<T>({
  title,
  columns,
  rows,
  none,
  onOpenItem,
  openItemOf,
}: {
  title: string;
  columns: ReadonlyArray<Column<T>>;
  rows: ReadonlyArray<T & { id: number }>;
  none: string;
  onOpenItem?: (itemId: number) => void;
  openItemOf?: (row: T) => number | null;
}) {
  return (
    <Panel title={title} density="compact">
      <DataTable
        label={title}
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        onRowAction={
          onOpenItem && openItemOf
            ? (row) => {
                const itemId = openItemOf(row);
                if (itemId !== null) onOpenItem(itemId);
              }
            : undefined
        }
        empty={<Text tone="muted">{none}</Text>}
      />
    </Panel>
  );
}

function ScreenRecord({ screen }: { screen: ScreenOut }) {
  const { batch } = screen;
  const order = batchOrder(screen);
  return (
    <Stack gap="sm">
      <KeyValue
        items={[
          { label: "Verdict", value: screen.verdict },
          { label: "Model", value: `${batch.model} (${batch.backend})` },
          { label: "Prompt version", value: batch.prompt_version },
          { label: "Batch", value: String(batch.batch_id) },
          { label: "Place in batch", value: `${batch.position + 1} of ${order.length}` },
          { label: "Screened", value: formatDateTime(screen.at) },
        ]}
      />
      <Text tone="muted">The batch, in order:</Text>
      <KeyValue
        items={order.map((entry) => ({ label: String(entry.place), value: entry.title }))}
      />
    </Stack>
  );
}

function Stage({ done, children }: { done: boolean; children: ReactNode }) {
  return <Badge tone={done ? "ok" : "neutral"}>{children}</Badge>;
}

interface TraceViewProps {
  trace: TraceOut;
  /** Called with the id of a stored item at the other end of a link. */
  onOpenItem?: (itemId: number) => void;
}

/** What the app knows about one item, from its first sighting to the screens it went through. */
export function TraceView({ trace, onOpenItem }: TraceViewProps) {
  const { item, status } = trace;
  const events = timelineOf(trace.events);
  const links = linkRows(trace);
  return (
    <Stack>
      <Panel title={item.title}>
        <Stack gap="sm">
          <Inline>
            <Badge>{item.source_key}</Badge>
            <Badge>{item.kind}</Badge>
            <Badge>{item.role}</Badge>
          </Inline>
          <Text tone="muted">
            Published {formatDate(item.published_at)} · first seen{" "}
            {formatDateTime(item.first_seen_at)}
          </Text>
          <ExternalLink href={item.url}>{item.url}</ExternalLink>
        </Stack>
      </Panel>
      <Panel title="Identifiers and sources">
        <KeyValue items={identityLines(trace.ids, trace.sightings)} />
      </Panel>
      <Notice tone={status.fell_out_at === null ? "info" : "warn"} title="Status">
        <Stack gap="sm">
          <span>{status.explanation}</span>
          <Inline gap="xs">
            <Stage done={status.ingested}>stored</Stage>
            <Stage done={status.embedded}>embedded</Stage>
            <Stage done={status.screened}>screened</Stage>
            <Stage done={status.shown}>shown</Stage>
          </Inline>
        </Stack>
      </Notice>
      <Panel title="Events">
        {events.length > 0 ? (
          <Timeline items={events} />
        ) : (
          <Text tone="muted">No events recorded.</Text>
        )}
      </Panel>
      <RecordsPanel
        title="Versions"
        columns={OBSERVATION_COLUMNS}
        rows={observationRows(trace.versions)}
        none="No versions recorded."
      />
      <RecordsPanel
        title="Observations"
        columns={OBSERVATION_COLUMNS}
        rows={observationRows(trace.observations)}
        none="No observations recorded."
      />
      <RecordsPanel<LinkRow>
        title="Links"
        columns={LINK_COLUMNS}
        rows={links}
        none="No links recorded."
        onOpenItem={onOpenItem}
        openItemOf={(row) => row.itemId}
      />
      <RecordsPanel
        title="Evidence"
        columns={EVIDENCE_COLUMNS}
        rows={evidenceRows(trace.evidence)}
        none="No evidence entered."
      />
      <Panel title="Screens">
        {trace.screens.length === 0 ? (
          <Text>{status.explanation}</Text>
        ) : (
          <Stack>
            {trace.screens.map((screen) => (
              <ScreenRecord key={`${screen.batch.batch_id}:${screen.at}`} screen={screen} />
            ))}
          </Stack>
        )}
      </Panel>
    </Stack>
  );
}

const LINK_COLUMNS: Column<LinkRow>[] = [
  { key: "direction", header: "Direction", width: "narrow", cell: (row) => row.direction },
  { key: "rel", header: "Relation", cell: (row) => row.rel, isRowHeader: true },
  { key: "target", header: "Target", width: "wide", cell: (row) => row.target },
  {
    key: "item",
    header: "Stored item",
    width: "narrow",
    cell: (row) => (row.itemId === null ? "—" : `#${row.itemId}`),
  },
  { key: "created", header: "Recorded", cell: (row) => row.created },
];

interface ItemTraceProps {
  itemId: number;
  onOpenItem: (itemId: number) => void;
}

/** The trace of one stored item, loaded by its id, with the form to record it as missed. */
export function ItemTrace({ itemId, onOpenItem }: ItemTraceProps) {
  const result = useGetItemTrace(itemId);
  if (result.isPending) return <Text tone="muted">Loading the trace…</Text>;
  if (result.isError || result.data === undefined) {
    return <Notice tone="danger" title="The trace could not be loaded" />;
  }
  if (result.data.status === 404) {
    return <Notice tone="warn" title={`There is no item ${itemId}`} />;
  }
  if (result.data.status !== 200) {
    return <Notice tone="danger" title="The trace could not be loaded" />;
  }
  const trace = result.data.data;
  return (
    <Stack>
      <TraceView trace={trace} onOpenItem={onOpenItem} />
      <MissedForm key={trace.item.id} reference={ownReference(trace.ids, trace.item.url)} />
    </Stack>
  );
}
