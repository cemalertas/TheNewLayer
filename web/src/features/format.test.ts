import { describe, expect, it } from "vitest";
import { formatDate, formatDateTime } from "./format";

describe("format", () => {
  it("formats UTC times in local time with the date", () => {
    // 21:30 UTC on the 28th is already the 29th in Istanbul (UTC+3, no daylight saving).
    expect(formatDateTime("2026-11-28T21:30:00Z", "Europe/Istanbul")).toBe("2026-11-29 00:30");
    expect(formatDateTime("2026-11-28T21:30:00Z", "UTC")).toBe("2026-11-28 21:30");
    expect(formatDate("2026-11-28T21:30:00Z", "Europe/Istanbul")).toBe("2026-11-29");
  });

  it("reads a time without a zone as UTC", () => {
    expect(formatDateTime("2026-11-28T21:30:00", "Europe/Istanbul")).toBe("2026-11-29 00:30");
    expect(formatDateTime("2026-11-28T21:30:00+03:00", "UTC")).toBe("2026-11-28 18:30");
  });

  it("uses the local zone of the browser when none is given", () => {
    const at = new Date("2026-07-04T12:15:00Z");
    const pad = (n: number) => String(n).padStart(2, "0");
    const local = `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())} ${pad(at.getHours())}:${pad(at.getMinutes())}`;
    expect(formatDateTime("2026-07-04T12:15:00Z")).toBe(local);
  });

  it("shows a dash for a missing or unreadable time", () => {
    expect(formatDateTime(null)).toBe("—");
    expect(formatDate(undefined)).toBe("—");
    expect(formatDateTime("not a time")).toBe("not a time");
  });
});
