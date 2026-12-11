import { describe, it, expect } from "vitest";
import { toISODate, isDateInSlidingWindow } from "./dateUtils";

describe("dateUtils - Server-Bounded Sliding Window & Formatting", () => {
  it("formats Date to YYYY-MM-DD correctly", () => {
    const d = new Date(2026, 8, 19);
    expect(toISODate(d)).toBe("2026-09-19");
  });

  it("enables only dates within explicit server windowStart and windowEnd", () => {
    const wednesday = new Date(2026, 8, 16);
    const thursday = new Date(2026, 8, 17);
    const sunday = new Date(2026, 8, 20);
    const monday = new Date(2026, 8, 21);

    expect(isDateInSlidingWindow(wednesday, "2026-09-17", "2026-09-20")).toBe(
      false,
    );
    expect(isDateInSlidingWindow(thursday, "2026-09-17", "2026-09-20")).toBe(
      true,
    );
    expect(isDateInSlidingWindow(sunday, "2026-09-17", "2026-09-20")).toBe(
      true,
    );
    expect(isDateInSlidingWindow(monday, "2026-09-17", "2026-09-20")).toBe(
      false,
    );
  });

  it("disables dates when server window bounds have not loaded", () => {
    const thursday = new Date(2026, 8, 17);
    expect(isDateInSlidingWindow(thursday)).toBe(false);
    expect(isDateInSlidingWindow(thursday, "2026-09-17")).toBe(false);
  });
});
