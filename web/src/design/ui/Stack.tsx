import type { ReactNode } from "react";
import { cx } from "./cx";
import { GAP_CLASS, type Gap } from "./shared";

interface StackProps {
  gap?: Gap;
  children: ReactNode;
}

/** Children one under the other. */
export function Stack({ gap = "md", children }: StackProps) {
  return <div className={cx("flex flex-col", GAP_CLASS[gap])}>{children}</div>;
}
