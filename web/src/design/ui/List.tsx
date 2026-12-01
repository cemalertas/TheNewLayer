import type { ReactNode } from "react";

interface ListProps {
  items: ReadonlyArray<{ id: string | number; content: ReactNode }>;
}

/** A bulleted list of short statements. */
export function List({ items }: ListProps) {
  return (
    <ul className="m-0 flex list-disc flex-col gap-1 pl-5 text-sm text-text">
      {items.map((item) => (
        <li key={item.id}>{item.content}</li>
      ))}
    </ul>
  );
}
