import { vi } from 'vitest';

vi.mock('../utils/api', () => ({
  fetchAppConfig: vi.fn().mockResolvedValue({
    window_start: '2026-09-17',
    window_end: '2026-09-20',
    default_date: '2026-09-17',
    gateway_codes: ['NYC', 'MIA', 'CLT', 'LON', 'PAR', 'AMS', 'FRA'],
    showcase_corridors: [
      { id: 'nyc-dom', origin: 'NYC', destination: 'DOM', title: '🗽 New York → Dominica', badge: 'Nonstop or Stitched' },
      { id: 'mia-dom', origin: 'MIA', destination: 'DOM', title: '🏖️ Miami → Dominica', badge: 'Direct / Feeder' },
      { id: 'par-dom', origin: 'PAR', destination: 'DOM', title: '🥐 Paris → Dominica', badge: 'Flight + Ferry' },
      { id: 'lon-dom', origin: 'LON', destination: 'DOM', title: '🇬🇧 London → Dominica', badge: 'Stitched Flight' },
    ],
  }),
  fetchLocations: vi.fn().mockResolvedValue([
    { id: 1, code: 'JFK', name: 'John F. Kennedy International Airport', city: 'New York', location_type: 'APT', parent_code: null, has_children: false, transport_badge: 'AIR' },
    { id: 2, code: 'LHR', name: 'London Heathrow Airport', city: 'London', location_type: 'APT', parent_code: null, has_children: false, transport_badge: 'AIR' }
  ]),
  fetchAvailableDates: vi.fn().mockResolvedValue({ available_dates: [] }),
  searchRoutes: vi.fn().mockResolvedValue({ results: [] }),
  submitReport: vi.fn().mockResolvedValue({ ok: true })
}));
// Mock IntersectionObserver
class IntersectionObserverMock {
  constructor() {}
  disconnect() {}
  observe() {}
  takeRecords() { return []; }
  unobserve() {}
}
vi.stubGlobal('IntersectionObserver', IntersectionObserverMock);
