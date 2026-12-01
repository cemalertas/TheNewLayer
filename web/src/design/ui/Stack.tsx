import type { ReactNode } from "react";
import { cx } from "./cx";
import { GAP_CLASS, type Gap } from "./shared";

interface StackProps {
  gap?: Gap;
  /** Fill the height of the parent, so that a `Fill` child can take the rest and scroll. */
  fill?: boolean;
  children: ReactNode;
}

/** Children one under the other. */
export function Stack({ gap = "md", fill = false, children }: StackProps) {
  return (
    <div className={cx("flex flex-col", fill && "h-full min-h-0", GAP_CLASS[gap])}>{children}</div>
  );
}
