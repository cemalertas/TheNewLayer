import type { ReactNode } from "react";
import { cx } from "./cx";
import type { Density } from "./shared";

interface PanelProps {
  title?: string;
  actions?: ReactNode;
  density?: Density;
  children: ReactNode;
}

/** A bordered surface with an optional title line. */
export function Panel({ title, actions, density = "regular", children }: PanelProps) {
  return (
    <section className="rounded-md border border-border bg-surface">
      {title || actions ? (
        <header className="flex items-center justify-between gap-2 border-b border-border px-3 py-2">
          <h2 className="m-0 text-sm font-semibold text-text">{title}</h2>
          {actions}
        </header>
      ) : null}
      <div className={cx(density === "compact" ? "p-2" : "p-4")}>{children}</div>
    </section>
  );
}
