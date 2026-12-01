import { createRootRoute, Outlet } from "@tanstack/react-router";
import { useEventStream } from "../api/events";
import { AppShell, NavLink, StatusDot } from "../design/ui";

function Root() {
  const { connected } = useEventStream({});
  return (
    <AppShell
      title="TheNewLayer"
      navigation={<NavLink to="/">Overview</NavLink>}
      status={
        <StatusDot
          tone={connected ? "ok" : "warn"}
          label={connected ? "Live updates connected" : "Live updates disconnected"}
        />
      }
    >
      <Outlet />
    </AppShell>
  );
}

export const Route = createRootRoute({ component: Root });
