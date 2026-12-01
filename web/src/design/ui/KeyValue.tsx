import type { ReactNode } from "react";

interface KeyValueProps {
  items: ReadonlyArray<{ label: string; value: ReactNode }>;
}

/** Labelled facts in two columns. */
export function KeyValue({ items }: KeyValueProps) {
  return (
    <dl className="m-0 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm">
      {items.map((item) => (
        <div key={item.label} className="contents">
          <dt className="text-muted">{item.label}</dt>
          <dd className="m-0 min-w-0 break-words text-text">{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}
