/**
 * Utility functions for date formatting and server-bounded calendar checks.
 */

const pad = (n: number): string => n.toString().padStart(2, "0");

/**
 * Formats a Date to YYYY-MM-DD using local time components to prevent UTC date shifting.
 */
export const toISODate = (d: Date): string =>
  `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

/**
 * Checks whether a calendar date falls inside the server-provided sliding window
 * (`windowStart`..`windowEnd`, inclusive, formatted as YYYY-MM-DD).
 */
export const isDateInSlidingWindow = (
  date: Date,
  windowStart?: string,
  windowEnd?: string,
): boolean => {
  if (!windowStart || !windowEnd) {
    return false;
  }
  const dateStr = toISODate(date);
  return dateStr >= windowStart && dateStr <= windowEnd;
};
