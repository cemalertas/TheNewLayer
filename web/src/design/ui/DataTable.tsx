import { observeElementRect, useVirtualizer, type Virtualizer } from "@tanstack/react-virtual";
import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  Column as AriaColumn,
  Cell,
  Row,
  Table,
  TableBody,
  TableHeader,
} from "react-aria-components";
import { cx } from "./cx";

/** A column: how to title it and how to draw one record's cell. */
export interface Column<T> {
  key: string;
  header: string;
  cell: (row: T) => ReactNode;
  /** The column that names the row for a screen reader. */
  isRowHeader?: boolean;
  align?: "start" | "end";
  width?: "narrow" | "regular" | "wide";
}

interface DataTableProps<T> {
  /** Names the table for a screen reader. */
  label: string;
  columns: ReadonlyArray<Column<T>>;
  rows: ReadonlyArray<T>;
  getRowId: (row: T) => string | number;
  /** Called with the record when the user presses Enter on a row, or clicks it twice. */
  onRowAction?: (row: T) => void;
  /**
   * Called once when the user scrolls near the last row of the current list. "The current
   * list" is its first id, last id and length together, so a refetch or a filter change that
   * ends with a list of the same length still calls it again. Pass nothing when there is no
   * more to load.
   */
  onEndReached?: () => void;
  /**
   * Raise this number to let `onEndReached` be called again for the same list: a page fetch
   * failed and the user asked to retry. Nothing retries by itself, so a failing server is not
   * hit in a loop.
   */
  endRetry?: number;
  /** Shown instead of the table body when there are no rows. */
  empty?: ReactNode;
}

const WIDTH = { narrow: "w-24", regular: "w-48", wide: "w-96" };
const OVERSCAN = 8;
/** How many rows before the last one count as "near the end". */
const END_MARGIN = 5;
/** Used only when the row height token cannot be read (no stylesheet, as in tests). */
const FALLBACK_ROW_HEIGHT = 32;
const TOP_SPACER = "__top-spacer";
const BOTTOM_SPACER = "__bottom-spacer";

/** The value of the `--tnl-row-height` token in pixels, or `null` when it cannot be read. */
function readRowHeight(element: HTMLElement): number | null {
  const raw = getComputedStyle(element).getPropertyValue("--tnl-row-height").trim();
  const value = Number.parseFloat(raw);
  if (!Number.isFinite(value) || value <= 0) return null;
  if (raw.endsWith("rem")) {
    return value * Number.parseFloat(getComputedStyle(document.documentElement).fontSize);
  }
  return value;
}

/**
 * `observeElementRect` of the virtualizer, with one change: a height of 0 is read as the
 * height of the window. React Aria draws the table one render after the layout effect in
 * which the virtualizer first measures its scroll element, so that first read is 0, the range
 * of visible rows is empty, and the rows would appear only when the ResizeObserver reports a
 * size. A page that is not being drawn (a hidden tab or pane) never gets that report, and
 * the list stays empty. The real size replaces the guess as soon as it is known.
 */
function observeRect(
  instance: Virtualizer<HTMLDivElement, Element>,
  report: (rect: { width: number; height: number }) => void,
) {
  return observeElementRect(instance, (rect) => {
    const guess = instance.targetWindow?.innerHeight ?? 0;
    report(rect.height > 0 ? rect : { width: rect.width, height: guess });
  });
}

type Item<T> =
  | { kind: "spacer"; id: string; height: number }
  | { kind: "row"; id: string | number; row: T };

/**
 * A table of records. Only the rows near the viewport are in the DOM (TanStack Virtual); the
 * keyboard moves between rows through React Aria. Spacer rows stand in for the rest and are
 * disabled, so the keyboard skips them.
 */
export function DataTable<T>({
  label,
  columns,
  rows,
  getRowId,
  onRowAction,
  onEndReached,
  endRetry = 0,
  empty,
}: DataTableProps<T>) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const [rowHeight, setRowHeight] = useState(FALLBACK_ROW_HEIGHT);

  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => rowHeight,
    overscan: OVERSCAN,
    observeElementRect: observeRect,
  });

  useLayoutEffect(() => {
    const element = scrollRef.current;
    const height = element ? readRowHeight(element) : null;
    if (height !== null) setRowHeight(height);
  }, []);

  // biome-ignore lint/correctness/useExhaustiveDependencies: measure again once the row height token is read
  useEffect(() => {
    virtualizer.measure();
  }, [virtualizer, rowHeight]);

  const virtualRows = virtualizer.getVirtualItems();
  const first = virtualRows[0];
  const last = virtualRows[virtualRows.length - 1];
  const topHeight = first ? first.start : 0;
  const bottomHeight = last ? virtualizer.getTotalSize() - last.end : 0;
  const lastIndex = last ? last.index : -1;

  const firstRow = rows[0];
  const lastRow = rows[rows.length - 1];
  const listKey =
    firstRow === undefined || lastRow === undefined
      ? ""
      : `${getRowId(firstRow)}|${getRowId(lastRow)}|${rows.length}|${endRetry}`;
  const firedFor = useRef("");
  useEffect(() => {
    if (!onEndReached || listKey === "") {
      firedFor.current = "";
      return;
    }
    if (lastIndex >= rows.length - 1 - END_MARGIN && firedFor.current !== listKey) {
      firedFor.current = listKey;
      onEndReached();
    }
  }, [onEndReached, listKey, rows.length, lastIndex]);

  const items: Item<T>[] = [];
  if (topHeight > 0) items.push({ kind: "spacer", id: TOP_SPACER, height: topHeight });
  for (const virtual of virtualRows) {
    const row = rows[virtual.index];
    if (row !== undefined) items.push({ kind: "row", id: getRowId(row), row });
  }
  if (bottomHeight > 0) items.push({ kind: "spacer", id: BOTTOM_SPACER, height: bottomHeight });

  function handleAction(key: string | number) {
    const row = rows.find((candidate) => getRowId(candidate) === key);
    if (row !== undefined) onRowAction?.(row);
  }

  return (
    <div
      ref={scrollRef}
      className="max-h-full min-h-0 overflow-auto rounded-md border border-border bg-surface"
    >
      <Table
        aria-label={label}
        selectionMode="single"
        selectionBehavior="replace"
        disabledKeys={[TOP_SPACER, BOTTOM_SPACER]}
        onRowAction={onRowAction ? (key) => handleAction(key as string | number) : undefined}
        className="w-full border-separate border-spacing-0 text-sm"
      >
        <TableHeader className="sticky top-0 z-10 bg-surface">
          {columns.map((column) => (
            <AriaColumn
              key={column.key}
              id={column.key}
              isRowHeader={column.isRowHeader}
              className={cx(
                "border-b border-border px-3 py-2 text-xs font-medium text-muted",
                column.align === "end" ? "text-right" : "text-left",
                column.width && WIDTH[column.width],
              )}
            >
              {column.header}
            </AriaColumn>
          ))}
        </TableHeader>
        <TableBody
          items={items}
          dependencies={[columns]}
          renderEmptyState={() => (rows.length === 0 ? <div className="p-4">{empty}</div> : null)}
        >
          {(item) =>
            item.kind === "spacer" ? (
              <Row id={item.id} style={{ height: item.height }}>
                <Cell colSpan={columns.length} className="p-0" />
              </Row>
            ) : (
              <Row
                id={item.id}
                className="h-(--tnl-row-height) cursor-default outline-none data-focus-visible:outline-2 data-focus-visible:-outline-offset-2 data-focus-visible:outline-accent data-hovered:bg-raised data-selected:bg-raised"
              >
                {columns.map((column) => (
                  <Cell
                    key={column.key}
                    className={cx(
                      "max-w-0 truncate border-b border-border px-3 text-text",
                      column.align === "end" && "text-right",
                    )}
                  >
                    {column.cell(item.row)}
                  </Cell>
                ))}
              </Row>
            )
          }
        </TableBody>
      </Table>
    </div>
  );
}
