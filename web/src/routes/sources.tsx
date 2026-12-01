import { createFileRoute } from "@tanstack/react-router";
import { SourcesView } from "../features/sources/SourcesView";

export const Route = createFileRoute("/sources")({ component: SourcesView });
