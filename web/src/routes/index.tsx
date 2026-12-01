import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { InboxView } from "../features/inbox/InboxView";

function Inbox() {
  const navigate = useNavigate();
  return (
    <InboxView
      onOpenItem={(itemId) =>
        void navigate({ to: "/trace/$itemId", params: { itemId: String(itemId) } })
      }
    />
  );
}

export const Route = createFileRoute("/")({ component: Inbox });
