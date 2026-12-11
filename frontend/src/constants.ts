export const API_TIMEOUT_MS = 15_000;
export const PORTFOLIO_API_BASE =
  import.meta.env.VITE_PORTFOLIO_API_URL?.trim() ||
  "https://portfolio-api.rajivwallace.com/api";
export const REPORT_SUCCESS_CLOSE_MS = 2_000;
export const MAX_REPORT_NOTE_LENGTH = 1_000;
export const MIN_LOCATION_CODE_LENGTH = 3;
