import type { BackendOut, BacklogOut, SourceOut } from "../../api/generated/model";
import {
  Badge,
  Button,
  type Column,
  DataTable,
  EmptyState,
  Inline,
  KeyValue,
  List,
  Notice,
  PageHeader,
  Panel,
  Stack,
  Text,
} from "../../design/ui";
import { formatDateTime } from "../format";
import {
  against,
  backendNeedsResume,
  backendTone,
  canPause,
  canResume,
  detailText,
  groupByRole,
  isRunnable,
  isRunning,
  runSummary,
  stateLabel,
} from "./sourceModel";
import { useSources } from "./useSources";

interface Actions {
  running: ReadonlySet<string>;
  busy: ReadonlySet<string>;
  run: (key: string) => void;
  pause: (key: string) => void;
  resume: (key: string) => void;
}

function sourceColumns(actions: Actions): Column<SourceOut>[] {
  return [
    { key: "name", header: "Source", isRowHeader: true, width: "regular", cell: (s) => s.name },
    {
      key: "state",
      header: "State",
      width: "narrow",
      cell: (s) => {
        const { label, tone } = stateLabel(s, isRunning(s, actions.running));
        return <Badge tone={tone}>{label}</Badge>;
      },
    },
    {
      key: "last_success",
      header: "Last success",
      cell: (s) => formatDateTime(s.last_success_at),
    },
    { key: "next_run", header: "Next run", cell: (s) => formatDateTime(s.next_run_at) },
    { key: "total", header: "Items", align: "end", width: "narrow", cell: (s) => s.items_total },
    { key: "day", header: "Last 24 h", align: "end", width: "narrow", cell: (s) => s.items_24h },
    {
      key: "rejected",
      header: "Rejected",
      align: "end",
      width: "narrow",
      cell: (s) => s.rejected_unresolved,
    },
    { key: "last_run", header: "Last run", width: "wide", cell: (s) => runSummary(s) },
    { key: "detail", header: "Error or reason", width: "wide", cell: (s) => detailText(s) },
    {
      key: "actions",
      header: "Actions",
      width: "wide",
      cell: (s) => {
        const active = isRunning(s, actions.running);
        const busy = actions.busy.has(s.key);
        return (
          <Inline gap="xs">
            <Button
              label={`Run ${s.name} now`}
              isDisabled={!isRunnable(s) || active || busy}
              onPress={() => actions.run(s.key)}
            >
              Run now
            </Button>
            {canPause(s) ? (
              <Button
                variant="quiet"
                label={`Pause ${s.name}`}
                isDisabled={busy}
                onPress={() => actions.pause(s.key)}
              >
                Pause
              </Button>
            ) : null}
            {canResume(s) ? (
              <Button
                variant="quiet"
                label={`Resume ${s.name}`}
                isDisabled={busy}
                onPress={() => actions.resume(s.key)}
              >
                Resume
              </Button>
            ) : null}
          </Inline>
        );
      },
    },
  ];
}

function Backlog({ backlog }: { backlog: BacklogOut }) {
  const kinds = Object.entries(backlog.queue);
  return (
    <Panel title="Backlog">
      <Stack gap="sm">
        {kinds.length === 0 ? (
          <Text tone="muted">The queue is empty.</Text>
        ) : (
          <KeyValue
            items={kinds.map(([kind, states]) => ({
              label: kind,
              value: Object.entries(states)
                .map(([state, count]) => `${state} ${count}`)
                .join(", "),
            }))}
          />
        )}
        <KeyValue
          items={[
            { label: "Items without a vector", value: backlog.unembedded },
            { label: "Items not screened", value: backlog.unscreened },
          ]}
        />
        {backlog.dead_jobs.length === 0 ? (
          <Text tone="muted">No dead jobs.</Text>
        ) : (
          <Stack gap="xs">
            <Text>Dead jobs</Text>
            <List
              items={backlog.dead_jobs.map((job) => ({
                id: job.id,
                content: `#${job.id} ${job.kind}, ${job.attempts} attempts: ${job.last_error ?? "no error recorded"}`,
              }))}
            />
          </Stack>
        )}
      </Stack>
    </Panel>
  );
}

function Coverage({ sources }: { sources: ReadonlyArray<SourceOut> }) {
  const gapped = sources.filter((s) => s.coverage_gaps.length > 0);
  return (
    <Panel title="Coverage gaps">
      {gapped.length === 0 ? (
        <Text tone="muted">No source has a gap in its coverage.</Text>
      ) : (
        <KeyValue
          items={gapped.map((s) => ({
            label: s.name,
            value: s.coverage_gaps
              .map((gap) => `${formatDateTime(gap.start)} to ${formatDateTime(gap.end)}`)
              .join("; "),
          }))}
        />
      )}
    </Panel>
  );
}

function Backends({
  backends,
  onResume,
}: {
  backends: ReadonlyArray<BackendOut>;
  onResume: (backend: string) => void;
}) {
  return (
    <Panel title="AI backends">
      <Stack gap="sm">
        {backends.map((b) => (
          <Stack key={b.backend} gap="xs">
            <Inline justify="between">
              <Inline>
                <Text>{b.backend}</Text>
                <Badge tone={backendTone(b)}>
                  {!b.enabled ? "closed" : backendNeedsResume(b) ? "paused" : "open"}
                </Badge>
              </Inline>
              {backendNeedsResume(b) ? (
                <Button label={`Resume ${b.backend}`} onPress={() => onResume(b.backend)}>
                  Resume
                </Button>
              ) : null}
            </Inline>
            <KeyValue
              items={[
                { label: "Calls", value: against(b.calls_today, b.daily_calls, "calls") },
                { label: "Items", value: against(b.items_today, b.daily_items, "items") },
                ...(b.paused_until !== null
                  ? [{ label: "Paused until", value: formatDateTime(b.paused_until) }]
                  : []),
              ]}
            />
            {b.reason ? (
              <Notice tone="warn" title={b.enabled ? "Paused" : `${b.backend} is closed`}>
                {b.reason}
              </Notice>
            ) : null}
          </Stack>
        ))}
      </Stack>
    </Panel>
  );
}

/** The Sources screen: every registry source with its state, the backlog, gaps and backends. */
export function SourcesView() {
  const sources = useSources();
  const { report } = sources;

  if (report === null) {
    return (
      <Stack>
        <PageHeader title="Sources" />
        {sources.failed ? (
          <Notice tone="danger" title="The sources could not be loaded">
            <Button onPress={sources.retry}>Try again</Button>
          </Notice>
        ) : (
          <EmptyState title="Loading sources…" />
        )}
      </Stack>
    );
  }

  const columns = sourceColumns({
    running: sources.running,
    busy: sources.busy,
    run: (key) => void sources.run(key),
    pause: (key) => void sources.pause(key),
    resume: (key) => void sources.resumeSource(key),
  });

  return (
    <Stack>
      <PageHeader
        title="Sources"
        description="Every source of the registry, what it delivered and what is waiting."
      />
      {sources.connected ? null : (
        <Notice tone="warn" title="Live updates are disconnected">
          Run progress appears when the connection returns.
        </Notice>
      )}
      {sources.message ? <Notice tone={sources.message.tone}>{sources.message.text}</Notice> : null}
      {groupByRole(report.sources).map(([role, rows]) => (
        <Panel key={role} title={`${role} sources`} density="compact">
          <DataTable
            label={`${role} sources`}
            columns={columns}
            rows={rows}
            getRowId={(row) => row.key}
          />
        </Panel>
      ))}
      <Backlog backlog={report.backlog} />
      <Coverage sources={report.sources} />
      <Backends
        backends={report.governor.backends}
        onResume={(b) => void sources.resumeBackend(b)}
      />
    </Stack>
  );
}
