import type { ReactNode } from "react";

interface EmptyStateProps {
  title: string;
  description?: string;
  action?: ReactNode;
}

/** What a list or a panel shows when there is nothing to show. */
export function EmptyState({ title, description, action }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center gap-2 px-4 py-8 text-center">
      <p className="m-0 text-base font-medium text-text">{title}</p>
      {description ? <p className="m-0 max-w-prose text-sm text-muted">{description}</p> : null}
      {action}
    </div>
  );
}
