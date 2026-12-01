import type { ReactNode } from "react";
import { cx } from "./cx";

interface TextProps {
  /** `muted` for secondary text. */
  tone?: "default" | "muted";
  children: ReactNode;
}

/** A paragraph of plain text. */
export function Text({ tone = "default", children }: TextProps) {
  return (
    <p className={cx("m-0 text-sm", tone === "muted" ? "text-muted" : "text-text")}>{children}</p>
  );
}
