import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { type Column, DataTable } from "./DataTable";

interface Row {
  id: number;
  title: string;
  source: string;
}

const columns: Column<Row>[] = [
  { key: "title", header: "Title", cell: (row) => row.title, isRowHeader: true },
  { key: "source", header: "Source", cell: (row) => row.source },
];

const rows: Row[] = [
  { id: 1, title: "First", source: "hn" },
  { id: 2, title: "Second", source: "arxiv" },
  { id: 3, title: "Third", source: "github" },
];

// jsdom does no layout: give every element a size so the virtualiser renders rows.
beforeAll(() => {
  vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(600);
  vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(800);
});

describe("DataTable", () => {
  it("renders a header and one row per record from column definitions", () => {
    render(<DataTable label="Items" columns={columns} rows={rows} getRowId={(row) => row.id} />);

    const headers = screen.getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(headers).toEqual(["Title", "Source"]);

    const body = screen.getAllByRole("row").slice(1);
    expect(body).toHaveLength(rows.length);
    expect(within(body[1] as HTMLElement).getByText("arxiv")).toBeTruthy();
  });

  it("calls onRowAction with the record on Enter", async () => {
    const onRowAction = vi.fn();
    const user = userEvent.setup();
    render(
      <DataTable
        label="Items"
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        onRowAction={onRowAction}
      />,
    );

    await user.tab();
    await user.keyboard("{ArrowDown}{Enter}");

    expect(onRowAction).toHaveBeenCalledExactlyOnceWith(rows[1]);
  });

  it("renders only the rows near the viewport of a long list", () => {
    const many = Array.from({ length: 1000 }, (_, i) => ({ id: i, title: `T${i}`, source: "hn" }));
    render(<DataTable label="Items" columns={columns} rows={many} getRowId={(row) => row.id} />);

    // The header, two spacer rows at most, and a window of data rows.
    expect(screen.getAllByRole("row").length).toBeLessThan(60);
    expect(screen.getByText("T0")).toBeTruthy();
  });

  it("calls onEndReached once for the current number of rows", () => {
    const onEndReached = vi.fn();
    const { rerender } = render(
      <DataTable
        label="Items"
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        onEndReached={onEndReached}
      />,
    );
    expect(onEndReached).toHaveBeenCalledTimes(1);

    rerender(
      <DataTable
        label="Items"
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        onEndReached={onEndReached}
      />,
    );
    expect(onEndReached).toHaveBeenCalledTimes(1);

    rerender(
      <DataTable
        label="Items"
        columns={columns}
        rows={[...rows, { id: 4, title: "Fourth", source: "hn" }]}
        getRowId={(row) => row.id}
        onEndReached={onEndReached}
      />,
    );
    expect(onEndReached).toHaveBeenCalledTimes(2);
  });
});
