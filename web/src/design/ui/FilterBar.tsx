import type { ReactNode } from "react";

interface FilterBarProps {
  /** Names the group for a screen reader. */
  label: string;
  /** The filter controls: `Select`, `TextField`. */
  children: ReactNode;
  /** Buttons at the end of the bar (apply, clear). */
  actions?: ReactNode;
}

/** A row of filter controls above a list. */
export function FilterBar({ label, children, actions }: FilterBarProps) {
  return (
    <fieldset
      aria-label={label}
      className="m-0 flex min-w-0 flex-wrap items-end gap-3 rounded-md border border-border bg-surface p-3"
    >
      {children}
      {actions ? <div className="ml-auto flex items-center gap-2">{actions}</div> : null}
    </fieldset>
  );
}
