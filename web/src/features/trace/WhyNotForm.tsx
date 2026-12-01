import { useState } from "react";
import { useWhyNot } from "../../api/generated";
import type { CandidateOut, WhyNotOut } from "../../api/generated/model";
import {
  Badge,
  Button,
  type Column,
  DataTable,
  Inline,
  List,
  Notice,
  Panel,
  Stack,
  Text,
  TextField,
} from "../../design/ui";
import { MissedForm } from "./MissedForm";
import { TraceView } from "./TraceView";

const EXAMPLES =
  "https://arxiv.org/abs/2401.12345, 10.1145/3580305, github.com/owner/repo, or a title";

const CANDIDATE_COLUMNS: Column<CandidateOut>[] = [
  { key: "id", header: "Item", width: "narrow", cell: (row) => `#${row.item_id}` },
  { key: "title", header: "Title", width: "wide", isRowHeader: true, cell: (row) => row.title },
];

function Candidates({
  title,
  list,
  onOpenItem,
}: {
  title: string;
  list: ReadonlyArray<CandidateOut>;
  onOpenItem: (itemId: number) => void;
}) {
  return (
    <Panel title={title} density="compact">
      <DataTable
        label={title}
        columns={CANDIDATE_COLUMNS}
        rows={list}
        getRowId={(row) => row.item_id}
        onRowAction={(row) => onOpenItem(row.item_id)}
      />
    </Panel>
  );
}

function Outcome({
  result,
  onOpenItem,
}: {
  result: WhyNotOut;
  onOpenItem: (itemId: number) => void;
}) {
  if (result.outcome === "found") {
    return (
      <Stack>
        {result.traces.map((trace) => (
          <TraceView key={trace.item.id} trace={trace} onOpenItem={onOpenItem} />
        ))}
      </Stack>
    );
  }
  if (result.outcome === "candidates") {
    return (
      <Candidates
        title="Stored items that may be the one you mean"
        list={result.candidates}
        onOpenItem={onOpenItem}
      />
    );
  }
  return (
    <Stack>
      <Panel title="Why it is not stored">
        <Stack gap="sm">
          {result.parsed.length > 0 ? (
            <Inline gap="xs">
              <Text tone="muted">Read as</Text>
              {result.parsed.map((id) => (
                <Badge key={`${id.scheme}:${id.value}`}>{`${id.scheme}:${id.value}`}</Badge>
              ))}
            </Inline>
          ) : null}
          <List
            items={result.reasons.map((reason, index) => ({
              id: `${index}:${reason}`,
              content: reason,
            }))}
          />
        </Stack>
      </Panel>
      {result.mentioned_by.length > 0 ? (
        <Candidates
          title="Stored items that mention it"
          list={result.mentioned_by}
          onOpenItem={onOpenItem}
        />
      ) : null}
    </Stack>
  );
}

interface WhyNotFormProps {
  /** Called with the id of a stored item the person chose. */
  onOpenItem: (itemId: number) => void;
  /** Called when a lookup starts, so that a screen under the form can step aside. */
  onLookup?: () => void;
}

/** "Why not?": paste any reference to an item and see whether it is stored, and if not, why. */
export function WhyNotForm({ onOpenItem, onLookup }: WhyNotFormProps) {
  const [reference, setReference] = useState("");
  const [asked, setAsked] = useState("");
  const lookup = useWhyNot();
  const result = lookup.data?.status === 200 ? lookup.data.data : null;
  const refused = lookup.isError || (lookup.data !== undefined && lookup.data.status !== 200);

  function submit() {
    const text = reference.trim();
    if (text === "") return;
    onLookup?.();
    setAsked(text);
    lookup.mutate({ data: { reference: text } });
  }

  return (
    <Stack>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <Inline gap="sm">
          <TextField
            label="Reference"
            type="search"
            width="wide"
            placeholder={EXAMPLES}
            value={reference}
            onChange={setReference}
          />
          <Button variant="primary" type="submit" isDisabled={lookup.isPending}>
            Look up
          </Button>
        </Inline>
      </form>
      {refused ? (
        <Notice tone="danger" title="The reference could not be looked up">
          The server did not accept it. Check it and try again.
        </Notice>
      ) : null}
      {result ? (
        <>
          <Outcome
            result={result}
            onOpenItem={(itemId) => {
              lookup.reset();
              onOpenItem(itemId);
            }}
          />
          <MissedForm key={asked} reference={asked} />
        </>
      ) : null}
    </Stack>
  );
}
