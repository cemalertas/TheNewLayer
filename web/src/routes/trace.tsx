import { createFileRoute, Outlet, useNavigate } from "@tanstack/react-router";
import { PageHeader, Stack } from "../design/ui";
import { WhyNotForm } from "../features/trace/WhyNotForm";

function TraceLayout() {
  const navigate = useNavigate();
  return (
    <Stack>
      <PageHeader
        title="Trace"
        description="Why an item is here, or why it is not: paste any reference to it."
      />
      <WhyNotForm
        onLookup={() => void navigate({ to: "/trace" })}
        onOpenItem={(itemId) =>
          void navigate({ to: "/trace/$itemId", params: { itemId: String(itemId) } })
        }
      />
      <Outlet />
    </Stack>
  );
}

export const Route = createFileRoute("/trace")({ component: TraceLayout });
