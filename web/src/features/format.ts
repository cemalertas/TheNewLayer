const MISSING = "—";

/** A time that carries a zone: `Z`, or an offset such as `+03:00`. */
const HAS_ZONE = /(Z|[+-]\d{2}:?\d{2})$/i;
const DATE_AND_TIME = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/;

/** The instant a server timestamp names. A time without a zone is UTC (the server's rule). */
function parse(value: string): Date | null {
  const text = value.trim();
  if (!DATE_AND_TIME.test(text)) return null;
  const date = new Date(HAS_ZONE.test(text) ? text : `${text.replace(" ", "T")}Z`);
  return Number.isNaN(date.getTime()) ? null : date;
}

function parts(date: Date, options: Intl.DateTimeFormatOptions, timeZone?: string) {
  const formatter = new Intl.DateTimeFormat("en-GB", { ...options, timeZone, hourCycle: "h23" });
  const found: Record<string, string> = {};
  for (const part of formatter.formatToParts(date)) found[part.type] = part.value;
  return found;
}

/** `2026-11-29`: the date of a UTC time in local time (`timeZone` only for tests). */
export function formatDate(value: string | null | undefined, timeZone?: string): string {
  if (value === null || value === undefined) return MISSING;
  const date = parse(value);
  if (date === null) return value;
  const p = parts(date, { year: "numeric", month: "2-digit", day: "2-digit" }, timeZone);
  return `${p.year}-${p.month}-${p.day}`;
}

/** `2026-11-29 00:30`: a UTC time in local time, with the date (`timeZone` only for tests). */
export function formatDateTime(value: string | null | undefined, timeZone?: string): string {
  if (value === null || value === undefined) return MISSING;
  const date = parse(value);
  if (date === null) return value;
  const p = parts(
    date,
    { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" },
    timeZone,
  );
  return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}`;
}
