import { createRootRoute, Outlet } from "@tanstack/react-router";
import { EventStreamProvider, useEventStream } from "../api/events";
import { AppShell, NavLink, StatusDot } from "../design/ui";

function Frame() {
  const { connected } = useEventStream({});
  return (
    <AppShell
      title="TheNewLayer"
      navigation={
        <>
          <NavLink to="/">Inbox</NavLink>
          <NavLink to="/trace">Trace</NavLink>
          <NavLink to="/sources">Sources</NavLink>
        </>
      }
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

/** The root owns the single event stream; views register handlers with `useEventStream`. */
function Root() {
  return (
    <EventStreamProvider>
      <Frame />
    </EventStreamProvider>
  );
}

export const Route = createRootRoute({ component: Root });
