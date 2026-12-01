import { describe, expect, it } from "vitest";
import { dateInputToEffectiveAt } from "@/utils/effective-date";

describe("dateInputToEffectiveAt", () => {
  it("uses the current instant when the selected calendar date is today", () => {
    const now = new Date(2026, 10, 2, 16, 25, 0, 0);
    expect(dateInputToEffectiveAt("2026-11-02", now)).toBe(now.toISOString());
  });

  it("converts an earlier calendar date from local midnight without forcing UTC midnight", () => {
    const now = new Date(2026, 10, 2, 16, 25, 0, 0);
    const expected = new Date(2026, 10, 1, 0, 0, 0, 0).toISOString();
    expect(dateInputToEffectiveAt("2026-11-01", now)).toBe(expected);
  });

  it("rejects malformed dates", () => {
    expect(() => dateInputToEffectiveAt("02-11-2026")).toThrow(/valid effective date/i);
    expect(() => dateInputToEffectiveAt("2026-02-30")).toThrow(/valid calendar date/i);
  });
});
