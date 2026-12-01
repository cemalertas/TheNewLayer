import type { ReactNode } from "react";
import { cx } from "./cx";
import { TONE_CLASS, type Tone } from "./shared";

interface TimelineProps {
  items: ReadonlyArray<{
    id: string | number;
    /** Already formatted for reading. */
    time: string;
    title: ReactNode;
    detail?: ReactNode;
    tone?: Tone;
  }>;
}

/** Events in order, each with a time, a title and an optional detail. */
export function Timeline({ items }: TimelineProps) {
  return (
    <ol className="m-0 flex list-none flex-col p-0">
      {items.map((item) => (
        <li
          key={item.id}
          className="relative grid grid-cols-[max-content_1fr] gap-x-3 border-l border-border pb-4 pl-4 last:pb-0"
        >
          <span
            aria-hidden="true"
            className={cx(
              "absolute top-1.5 -left-1 size-2 rounded-full",
              TONE_CLASS[item.tone ?? "neutral"].solid,
            )}
          />
          <time className="text-xs text-muted">{item.time}</time>
          <div className="min-w-0">
            <div className="text-sm text-text">{item.title}</div>
            {item.detail ? <div className="text-sm text-muted">{item.detail}</div> : null}
          </div>
        </li>
      ))}
    </ol>
  );
}
