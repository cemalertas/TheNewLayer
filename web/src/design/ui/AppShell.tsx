import { Link, type LinkProps } from "@tanstack/react-router";
import type { ReactNode } from "react";

interface AppShellProps {
  /** The name of the application, at the top of the navigation. */
  title: string;
  /** `NavLink`s. */
  navigation: ReactNode;
  /** The state of the connection or the system, at the foot of the navigation. */
  status?: ReactNode;
  children: ReactNode;
}

/** The frame of every screen: a navigation column and a main area. */
export function AppShell({ title, navigation, status, children }: AppShellProps) {
  return (
    <div className="flex h-full min-h-0 flex-col md:flex-row">
      <aside className="flex shrink-0 flex-col gap-4 border-b border-border bg-surface p-3 md:w-(--tnl-nav-width) md:border-r md:border-b-0">
        <p className="m-0 text-lg font-semibold text-text">{title}</p>
        <nav aria-label="Main" className="flex flex-row gap-1 md:flex-col">
          {navigation}
        </nav>
        {status ? <div className="text-xs text-muted md:mt-auto">{status}</div> : null}
      </aside>
      <main className="min-h-0 min-w-0 flex-1 overflow-auto p-6">{children}</main>
    </div>
  );
}

interface NavLinkProps {
  to: LinkProps["to"];
  children: ReactNode;
}

/** A link in the navigation; the current screen is marked. */
export function NavLink({ to, children }: NavLinkProps) {
  return (
    <Link
      to={to}
      className="rounded-sm px-2 py-1 text-sm text-muted no-underline hover:bg-raised hover:text-text"
      activeOptions={{ exact: to === "/" }}
      activeProps={{ className: "bg-raised text-text", "aria-current": "page" }}
    >
      {children}
    </Link>
  );
}
