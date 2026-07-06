export function ScoreBar({
  label,
  value,
  max = 10,
}: {
  label: string;
  value: number;
  max?: number;
}) {
  const pct = Math.min(100, Math.round((value / max) * 100));
  const color =
    pct >= 70 ? "bg-emerald-500" : pct >= 40 ? "bg-amber-500" : "bg-neutral-400";
  return (
    <div className="flex items-center gap-2 text-sm" title={`${label}: ${value}/${max}`}>
      <span className="w-20 shrink-0 text-neutral-500 dark:text-neutral-400">{label}</span>
      <div className="h-1.5 w-24 overflow-hidden rounded-full bg-neutral-200 dark:bg-neutral-700">
        <div className={`h-full ${color}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="tabular-nums text-neutral-600 dark:text-neutral-300">{value}</span>
    </div>
  );
}
