import { TrendDetail } from "./trend-detail";

export default async function TrendDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <TrendDetail id={id} />;
}
