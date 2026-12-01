import type { ReactNode } from "react";
import { cx } from "./cx";
import { TONE_CLASS, type Tone } from "./shared";

interface BadgeProps {
  tone?: Tone;
  children: ReactNode;
}

/** A short label with a tone. */
export function Badge({ tone = "neutral", children }: BadgeProps) {
  const t = TONE_CLASS[tone];
  return (
    <span
      className={cx(
        "inline-flex items-center rounded-sm px-1.5 text-xs font-medium whitespace-nowrap",
        t.fill,
        t.text,
      )}
    >
      {children}
    </span>
  );
}
