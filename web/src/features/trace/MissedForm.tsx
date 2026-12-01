import { useState } from "react";
import { useRecordMissed } from "../../api/generated";
import { Button, Inline, Notice, Panel, Stack, Text, TextField } from "../../design/ui";

interface MissedFormProps {
  /** What was looked up: the pasted reference, or the address of the traced item. */
  reference: string;
}

/**
 * "Record as missed": the owner met this item somewhere else before the app showed it. It
 * counts whether or not the item is stored; the server records the stage where it fell out.
 */
export function MissedForm({ reference }: MissedFormProps) {
  const [note, setNote] = useState("");
  const record = useRecordMissed();
  const saved = record.data?.status === 200 ? record.data.data : null;
  const refused = record.isError || (record.data !== undefined && record.data.status !== 200);

  return (
    <Panel title="Record as missed">
      <form
        onSubmit={(event) => {
          event.preventDefault();
          record.mutate({ data: { reference, note: note.trim() } });
        }}
      >
        <Stack gap="sm">
          <Text tone="muted">
            Met this item somewhere else first? Record it, with a note on where, even when it is
            stored: the stage where it was lost is kept.
          </Text>
          <Inline gap="sm">
            <TextField label="Note" value={note} onChange={setNote} />
            <Button type="submit" isDisabled={record.isPending}>
              Record as missed
            </Button>
          </Inline>
          {saved ? <Notice tone="ok">Recorded as missed (number {saved.id}).</Notice> : null}
          {refused ? (
            <Notice tone="danger" title="The miss could not be recorded">
              Nothing was saved. Try again.
            </Notice>
          ) : null}
        </Stack>
      </form>
    </Panel>
  );
}
