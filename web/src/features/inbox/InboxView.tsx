import {
  Button,
  DataTable,
  EmptyState,
  Fill,
  FilterBar,
  Inline,
  Notice,
  PageHeader,
  Select,
  Stack,
  Text,
  TextField,
} from "../../design/ui";
import { inboxColumns } from "./columns";
import { type RoleChoice, useInbox } from "./useInbox";

/** The choice that stands for "no filter" in a `Select`. */
const ANY = "__any";

const ROLE_OPTIONS = [
  { id: "all", label: "All" },
  { id: "technology", label: "Technology" },
  { id: "problem", label: "Problem" },
];

/** The kinds the connectors store. */
const KIND_OPTIONS = [
  "preprint",
  "story",
  "release",
  "issue",
  "question",
  "draft",
  "award",
  "recall",
  "article",
  "rule",
  "proposed_rule",
].map((kind) => ({ id: kind, label: kind }));

interface InboxViewProps {
  /** Called with the item id when a row is activated. */
  onOpenItem: (itemId: number) => void;
}

/** What the table shows while it has no rows. */
function EmptyRows({ loading, searching }: { loading: boolean; searching: boolean }) {
  if (loading) return <EmptyState title={searching ? "Searching…" : "Loading items…"} />;
  return (
    <EmptyState
      title={searching ? "No item matches" : "No items yet"}
      description={
        searching
          ? "Try other words, or another role."
          : "Items appear here when a source delivers them."
      }
    />
  );
}

/** The Inbox: every stored item, newest first, or the hits of a search. */
export function InboxView({ onOpenItem }: InboxViewProps) {
  const inbox = useInbox();
  const { filters, searching } = inbox;
  const sourceOptions = [{ id: ANY, label: "Any source" }, ...inbox.sourceOptions];
  const kindOptions = [{ id: ANY, label: "Any kind" }, ...KIND_OPTIONS];

  return (
    <Stack fill>
      <PageHeader title="Inbox" description="Everything the sources delivered, newest first." />
      <FilterBar label="Filter the inbox">
        <Select
          label="Role"
          options={ROLE_OPTIONS}
          value={filters.role}
          onChange={(id) => inbox.update({ role: (id ?? "all") as RoleChoice })}
        />
        <Select
          label="Source"
          options={sourceOptions}
          value={filters.source ?? ANY}
          onChange={(id) => inbox.update({ source: id === null || id === ANY ? null : id })}
          isDisabled={searching}
        />
        <Select
          label="Kind"
          options={kindOptions}
          value={filters.kind ?? ANY}
          onChange={(id) => inbox.update({ kind: id === null || id === ANY ? null : id })}
          isDisabled={searching}
        />
        <TextField
          label="Search"
          type="search"
          placeholder="Words from a title or an abstract"
          value={filters.text}
          onChange={(text) => inbox.update({ text })}
        />
      </FilterBar>
      {searching ? (
        <Text tone="muted">
          While the search box is filled, the source and kind filters are not used: a search takes
          only the text and the role.
        </Text>
      ) : null}
      {searching && !inbox.loading && !inbox.vectorUsed ? (
        <Notice tone="warn" title="The vector half of the search was not used">
          {inbox.note ?? "These are keyword results only."}
        </Notice>
      ) : null}
      {searching && !inbox.loading && inbox.vectorUsed && inbox.note ? (
        <Notice tone="info" title="Search note">
          {inbox.note}
        </Notice>
      ) : null}
      {inbox.arrived > 0 ? (
        <Notice tone="info">
          <Inline justify="between">
            <span>{inbox.arrived} new</span>
            <Button variant="primary" onPress={inbox.reload}>
              Reload the list
            </Button>
          </Inline>
        </Notice>
      ) : null}
      {inbox.failed ? (
        <Notice tone="danger" title="The list could not be loaded">
          <Button onPress={inbox.retry}>Try again</Button>
        </Notice>
      ) : null}
      <Fill>
        <DataTable
          label={searching ? "Search results" : "Items"}
          columns={inboxColumns(searching)}
          rows={inbox.rows}
          getRowId={(row) => row.item.id}
          onRowAction={(row) => onOpenItem(row.item.id)}
          onEndReached={inbox.loadMore}
          empty={<EmptyRows loading={inbox.loading} searching={searching} />}
        />
      </Fill>
    </Stack>
  );
}
