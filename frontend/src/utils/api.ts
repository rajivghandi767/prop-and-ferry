import { API_URL } from "../config";
import { API_TIMEOUT_MS } from "../constants";
import type {
  ApiResponse,
  AppConfigResponse,
  AvailableDatesResponse,
  Location,
} from "../types";

let locationsPromise: Promise<Location[]> | null = null;
let appConfigPromise: Promise<AppConfigResponse> | null = null;

function buildRequestSignal(
  callerSignal?: AbortSignal,
  timeoutMs = API_TIMEOUT_MS,
): AbortSignal {
  const timeoutSignal = AbortSignal.timeout(timeoutMs);
  return callerSignal
    ? AbortSignal.any([callerSignal, timeoutSignal])
    : timeoutSignal;
}

export const fetchAvailableDates = async (
  origin: string,
  destination: string,
  signal?: AbortSignal,
): Promise<AvailableDatesResponse> => {
  const params = new URLSearchParams({ origin, destination });
  const response = await fetch(
    `${API_URL}/api/routes/available-dates/?${params.toString()}`,
    {
      cache: "no-store",
      signal: buildRequestSignal(signal),
    },
  );
  if (!response.ok) {
    throw new Error("Failed to fetch available dates");
  }
  return (await response.json()) as AvailableDatesResponse;
};

export const searchRoutes = async (
  origin: string,
  destination: string,
  date?: string,
  filter = "all",
  signal?: AbortSignal,
): Promise<ApiResponse> => {
  const params = new URLSearchParams({
    origin,
    destination,
    filter,
  });
  if (date) {
    params.set("date", date);
  }
  const response = await fetch(
    `${API_URL}/api/routes/search/?${params.toString()}`,
    {
      cache: "no-store",
      signal: buildRequestSignal(signal),
    },
  );
  if (!response.ok) {
    let errorMessage = "Failed to fetch routes";
    try {
      const errorData = (await response.json()) as { error?: string };
      if (errorData.error) {
        errorMessage = errorData.error;
      }
    } catch {
      errorMessage = `HTTP ${response.status}: ${response.statusText || errorMessage}`;
    }
    throw new Error(errorMessage);
  }
  return (await response.json()) as ApiResponse;
};

/**
 * Fetches and caches the locations catalog once across all AirportSelect instances.
 * Intentionally does NOT bind a single consumer's AbortSignal to the shared fetch
 * so unmounting one input never cancels the in-flight request for sibling inputs.
 */
export const fetchLocations = async (): Promise<Location[]> => {
  locationsPromise ??= fetch(`${API_URL}/api/locations/`, {
    signal: AbortSignal.timeout(API_TIMEOUT_MS),
  })
    .then(async (response) => {
      if (!response.ok) {
        throw new Error("Failed to fetch locations");
      }
      return (await response.json()) as Location[];
    })
    .catch((err: unknown) => {
      locationsPromise = null;
      throw err;
    });
  return locationsPromise;
};

export const fetchAppConfig = async (): Promise<AppConfigResponse> => {
  appConfigPromise ??= fetch(`${API_URL}/api/config/`, {
    signal: AbortSignal.timeout(API_TIMEOUT_MS),
  })
    .then(async (response) => {
      if (!response.ok) {
        throw new Error("Failed to fetch app config");
      }
      return (await response.json()) as AppConfigResponse;
    })
    .catch((err: unknown) => {
      appConfigPromise = null;
      throw err;
    });
  return appConfigPromise;
};

export const submitReport = async (
  issueType: string,
  userNote: string,
): Promise<Response> => {
  const response = await fetch(`${API_URL}/api/reports/`, {
    method: "POST",
    signal: AbortSignal.timeout(API_TIMEOUT_MS),
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      issue_type: issueType,
      user_note: userNote,
    }),
  });
  if (!response.ok) {
    throw new Error("Failed to submit report");
  }
  return response;
};
