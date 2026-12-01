import type { ReactNode } from "react";
import { Button as AriaButton } from "react-aria-components";
import { cx } from "./cx";

interface ButtonProps {
  variant?: "primary" | "secondary" | "quiet";
  onPress?: () => void;
  isDisabled?: boolean;
  type?: "button" | "submit";
  /** Names the button for a screen reader when its text alone is ambiguous (a row action). */
  label?: string;
  children: ReactNode;
}

const VARIANT = {
  primary: "border-accent bg-accent text-on-accent data-hovered:opacity-90 data-pressed:opacity-80",
  secondary: "border-border bg-surface text-text data-hovered:bg-raised data-pressed:bg-raised",
  quiet:
    "border-transparent bg-transparent text-text data-hovered:bg-raised data-pressed:bg-raised",
};

/** A button. The variant says how much weight the action carries. */
export function Button({
  variant = "secondary",
  onPress,
  isDisabled,
  type = "button",
  label,
  children,
}: ButtonProps) {
  return (
    <AriaButton
      type={type}
      onPress={onPress}
      isDisabled={isDisabled}
      aria-label={label}
      className={cx(
        "inline-flex h-(--tnl-control-height) cursor-default items-center justify-center gap-2 rounded-sm border px-3 text-sm font-medium whitespace-nowrap",
        "data-disabled:opacity-50",
        VARIANT[variant],
      )}
    >
      {children}
    </AriaButton>
  );
}
