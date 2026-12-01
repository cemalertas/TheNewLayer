import { Badge, type Column } from "../../design/ui";
import { formatDate, formatDateTime } from "../format";
import type { InboxRow } from "./useInbox";

const MISSING = "—";

function rank(value: number | null | undefined): string {
  return value === null || value === undefined ? MISSING : String(value);
}

const TITLE: Column<InboxRow> = {
  key: "title",
  header: "Title",
  isRowHeader: true,
  width: "wide",
  cell: (row) => row.item.title,
};

/** Added after the title while a search is shown. */
const RANKS: Column<InboxRow>[] = [
  {
    key: "keyword_rank",
    header: "Keyword rank",
    align: "end",
    width: "narrow",
    cell: (row) => rank(row.hit?.keyword_rank),
  },
  {
    key: "vector_rank",
    header: "Vector rank",
    align: "end",
    width: "narrow",
    cell: (row) => rank(row.hit?.vector_rank),
  },
];

const DETAILS: Column<InboxRow>[] = [
  { key: "source", header: "Source", cell: (row) => row.item.source_key },
  { key: "kind", header: "Kind", width: "narrow", cell: (row) => row.item.kind },
  {
    key: "published",
    header: "Published",
    width: "narrow",
    cell: (row) => formatDate(row.item.published_at),
  },
  {
    key: "first_seen",
    header: "First seen",
    cell: (row) => formatDateTime(row.item.first_seen_at),
  },
  {
    key: "ids",
    header: "Identifiers",
    width: "wide",
    cell: (row) => (
      <>
        {row.item.ids.map((id) => (
          <Badge key={`${id.scheme}:${id.value}`}>{`${id.scheme}:${id.value}`}</Badge>
        ))}
      </>
    ),
  },
  {
    key: "state",
    header: "State",
    cell: (row) => (
      <>
        <Badge tone={row.item.embedded ? "ok" : "neutral"}>
          {row.item.embedded ? "embedded" : "no vector"}
        </Badge>
        <Badge tone={row.item.screened ? "ok" : "neutral"}>
          {row.item.screened ? "screened" : "not screened"}
        </Badge>
      </>
    ),
  },
];

const LIST_COLUMNS: ReadonlyArray<Column<InboxRow>> = [TITLE, ...DETAILS];
const SEARCH_COLUMNS: ReadonlyArray<Column<InboxRow>> = [TITLE, ...RANKS, ...DETAILS];

/** The columns of the list; a search adds the two rank columns after the title. */
export function inboxColumns(searching: boolean): ReadonlyArray<Column<InboxRow>> {
  return searching ? SEARCH_COLUMNS : LIST_COLUMNS;
}
