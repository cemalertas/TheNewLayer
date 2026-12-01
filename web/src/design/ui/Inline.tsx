import type { ReactNode } from "react";
import { cx } from "./cx";
import { GAP_CLASS, type Gap } from "./shared";

interface InlineProps {
  gap?: Gap;
  justify?: "start" | "between" | "end";
  children: ReactNode;
}

const JUSTIFY = { start: "justify-start", between: "justify-between", end: "justify-end" };

/** Children side by side, wrapping when the line is full. */
export function Inline({ gap = "sm", justify = "start", children }: InlineProps) {
  return (
    <div className={cx("flex flex-wrap items-center", GAP_CLASS[gap], JUSTIFY[justify])}>
      {children}
    </div>
  );
}
