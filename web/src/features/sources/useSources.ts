import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useEventStream } from "../../api/events";
import {
  getListSourcesQueryKey,
  useListSources,
  useResumeBackend,
  useRunSource,
  useSetSourceState,
} from "../../api/generated";
import type { SourcesOut } from "../../api/generated/model";

export interface Message {
  tone: "info" | "warn" | "danger";
  text: string;
}

/** The `source` of a run event, or `null`. */
function sourceOf(data: unknown): string | null {
  if (typeof data !== "object" || data === null) return null;
  const key = (data as { source?: unknown }).source;
  return typeof key === "string" ? key : null;
}

function detailOf(data: unknown, fallback: string): string {
  if (typeof data === "object" && data !== null) {
    const detail = (data as { detail?: unknown }).detail;
    if (typeof detail === "string") return detail;
  }
  return fallback;
}

function withKey(set: ReadonlySet<string>, key: string, on: boolean): ReadonlySet<string> {
  const next = new Set(set);
  if (on) next.add(key);
  else next.delete(key);
  return next;
}

/**
 * The state of the Sources screen: the server's report, the sources running now (from the run
 * events), and the actions. The report is read again when a run finishes, a job dies, a
 * backend pauses or the embedder reports progress.
 */
export function useSources() {
  const queryClient = useQueryClient();
  const query = useListSources();
  const [running, setRunning] = useState<ReadonlySet<string>>(new Set());
  const [busy, setBusy] = useState<ReadonlySet<string>>(new Set());
  const [message, setMessage] = useState<Message | null>(null);

  const refresh = () => void queryClient.invalidateQueries({ queryKey: getListSourcesQueryKey() });

  const { connected } = useEventStream({
    "source.run.started": (data) => {
      const key = sourceOf(data);
      if (key !== null) setRunning((current) => withKey(current, key, true));
    },
    "source.run.finished": (data) => {
      const key = sourceOf(data);
      if (key !== null) setRunning((current) => withKey(current, key, false));
      refresh();
    },
    "job.dead": refresh,
    "llm.paused": refresh,
    "embed.progress": refresh,
    reset: () => {
      setRunning(new Set());
      refresh();
    },
  });

  const runSource = useRunSource();
  const setState = useSetSourceState();
  const resumeBackend = useResumeBackend();

  /** Runs `action` with `key` marked busy, and reads the report again after it. */
  async function guarded(key: string, action: () => Promise<void>) {
    setBusy((current) => withKey(current, key, true));
    try {
      await action();
    } catch {
      setMessage({ tone: "danger", text: `The server did not answer for ${key}.` });
    } finally {
      setBusy((current) => withKey(current, key, false));
      refresh();
    }
  }

  const run = (key: string) =>
    guarded(key, async () => {
      const reply = await runSource.mutateAsync({ key });
      if (reply.status === 202) {
        const { job_id, already_active } = reply.data;
        setMessage({
          tone: "info",
          text: already_active
            ? `${key} is already queued or running (job ${job_id}).`
            : `Run of ${key} queued (job ${job_id}).`,
        });
      } else {
        setMessage({ tone: "warn", text: detailOf(reply.data, `${key} could not be run.`) });
      }
    });

  const setSourceState = (key: string, state: "active" | "paused") =>
    guarded(key, async () => {
      const reply = await setState.mutateAsync({ key, data: { state } });
      setMessage(
        reply.status === 200
          ? null
          : { tone: "warn", text: detailOf(reply.data, `${key} was not changed.`) },
      );
    });

  const resumeBackendNamed = (backend: string) =>
    guarded(backend, async () => {
      const reply = await resumeBackend.mutateAsync({ backend });
      setMessage(
        reply.status === 200
          ? null
          : { tone: "warn", text: detailOf(reply.data, `${backend} was not resumed.`) },
      );
    });

  const report: SourcesOut | null = query.data?.status === 200 ? query.data.data : null;
  const failed = query.isError || (query.data !== undefined && query.data.status !== 200);

  return {
    report,
    loading: query.isPending,
    failed,
    retry: () => void query.refetch(),
    connected,
    running,
    busy,
    message,
    run,
    pause: (key: string) => setSourceState(key, "paused"),
    resumeSource: (key: string) => setSourceState(key, "active"),
    resumeBackend: resumeBackendNamed,
  };
}
