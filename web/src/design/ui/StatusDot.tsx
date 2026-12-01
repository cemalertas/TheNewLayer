import { cx } from "./cx";
import { TONE_CLASS, type Tone } from "./shared";

interface StatusDotProps {
  tone?: Tone;
  /** What the dot means; read by a screen reader and shown as a tooltip. */
  label: string;
}

/** A small coloured dot. The colour never carries the meaning alone: `label` does. */
export function StatusDot({ tone = "neutral", label }: StatusDotProps) {
  return (
    <span
      role="img"
      aria-label={label}
      title={label}
      className={cx("inline-block size-2 shrink-0 rounded-full", TONE_CLASS[tone].solid)}
    />
  );
}
