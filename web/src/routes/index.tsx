import { createFileRoute } from "@tanstack/react-router";
import { useGetHealth } from "../api/generated";
import { KeyValue, Notice, PageHeader, Panel, Stack } from "../design/ui";

function Overview() {
  const health = useGetHealth();
  const data = health.data?.data;
  return (
    <Stack>
      <PageHeader title="Overview" description="The state of the server behind this page." />
      {health.isError ? (
        <Notice tone="danger" title="The server did not answer" />
      ) : (
        <Panel title="Health">
          <KeyValue
            items={[
              { label: "SQLite", value: data?.sqlite_version ?? "…" },
              { label: "Vector search", value: data ? (data.vec_available ? "yes" : "no") : "…" },
              { label: "Background work", value: data ? (data.background ? "on" : "off") : "…" },
            ]}
          />
        </Panel>
      )}
    </Stack>
  );
}

export const Route = createFileRoute("/")({ component: Overview });
