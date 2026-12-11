export type TransportBadge = "AIR" | "FERRY" | "AIR / FERRY";

export interface Location {
  id: number;
  code: string;
  name: string;
  city?: string;
  country?: string;
  location_type: string;
  parent_code?: string | null;
  has_children?: boolean;
  transport_badge?: TransportBadge;
}

export interface ShowcaseCorridor {
  id: string;
  origin: string;
  destination: string;
  title: string;
  badge: string;
}

export interface AppConfigResponse {
  window_start: string;
  window_end: string;
  default_date: string;
  gateway_codes: string[];
  showcase_corridors: ShowcaseCorridor[];
}

export interface LegEndpoint {
  code: string;
  name: string;
  city?: string;
}

export interface ApiLeg {
  is_ferry: boolean;
  origin: LegEndpoint;
  destination: LegEndpoint;
  carrier: {
    code: string;
    name: string;
    website?: string | null;
  };
  departure_date: string;
  arrival_date: string;
  departure_time: string;
  arrival_time: string;
  duration_minutes: number | null;
  flight_number?: string | null;
  aircraft_type?: string | null;
  days_of_operation?: string | null;

  price_text?: string | null;
  available_seats?: number | null;
  is_sold_out?: boolean;

  layover_text?: string;
  last_seen_at?: string | null;
}

export interface Itinerary {
  id: string;
  is_sold_out?: boolean;
  legs: ApiLeg[];
}

export interface AvailableDatesResponse {
  available_dates: string[];
  window_start?: string;
  window_end?: string;
}

export interface ApiResponse {
  date_was_changed: boolean;
  found_date: string;
  results: Itinerary[];
  available_dates?: string[];
  window_start?: string;
  window_end?: string;
}
