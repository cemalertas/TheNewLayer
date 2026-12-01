import type { ReactNode } from "react";
import { cx } from "./cx";
import { GAP_CLASS, type Gap } from "./shared";

interface SplitProps {
  /** The wide side. */
  primary: ReactNode;
  /** The fixed side (a detail pane, a filter column). */
  secondary: ReactNode;
  secondaryWidth?: "narrow" | "regular" | "wide";
  gap?: Gap;
}

const WIDTH = { narrow: "md:w-64", regular: "md:w-80", wide: "md:w-96" };

/** Two panes side by side; they stack on a narrow screen. */
export function Split({ primary, secondary, secondaryWidth = "regular", gap = "md" }: SplitProps) {
  return (
    <div className={cx("flex min-h-0 flex-col md:flex-row", GAP_CLASS[gap])}>
      <div className="min-w-0 flex-1">{primary}</div>
      <div className={cx("shrink-0", WIDTH[secondaryWidth])}>{secondary}</div>
    </div>
  );
}
