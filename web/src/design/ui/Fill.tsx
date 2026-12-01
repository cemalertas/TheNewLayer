import type { ReactNode } from "react";

interface FillProps {
  children: ReactNode;
}

/**
 * Takes the height the other children of a `Stack fill` leave over, and lets what it holds
 * (a `DataTable`) scroll inside it instead of growing the page.
 */
export function Fill({ children }: FillProps) {
  return <div className="flex min-h-0 flex-1 flex-col">{children}</div>;
}
