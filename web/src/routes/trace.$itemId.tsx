import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { Notice } from "../design/ui";
import { ItemTrace } from "../features/trace/TraceView";

function TraceOfItem() {
  const { itemId } = Route.useParams();
  const navigate = useNavigate();
  const id = /^\d+$/.test(itemId) ? Number(itemId) : null;
  if (id === null) return <Notice tone="warn" title={`"${itemId}" is not an item number`} />;
  return (
    <ItemTrace
      itemId={id}
      onOpenItem={(next) =>
        void navigate({ to: "/trace/$itemId", params: { itemId: String(next) } })
      }
    />
  );
}

export const Route = createFileRoute("/trace/$itemId")({ component: TraceOfItem });
