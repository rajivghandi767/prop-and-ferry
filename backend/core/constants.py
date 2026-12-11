"""
Global Constants for Route Discovery, Graph Stitching, and Caching.
"""

from enum import IntEnum, StrEnum
from http import HTTPStatus


class TransportFilter(StrEnum):
    ALL = "all"
    FERRY = "ferry"
    FLIGHT = "flight"


class TransportBadge(StrEnum):
    AIR = "AIR"
    FERRY = "FERRY"
    AIR_FERRY = "AIR / FERRY"


VALID_TRANSPORT_FILTERS: frozenset[str] = frozenset(TransportFilter)
DEFAULT_LIST_PAGE_SIZE: int = 50
MAX_LOCATION_CODE_LENGTH: int = 10

# --- FLIGHT CONFIGURATION (IATA) ---
TARGETS: list[str] = ["DOM"]
REGIONAL_HUBS: list[str] = [
    "ANU",
    "BGI",
    "UVF",
    "PTP",
    "FDF",
    "SXM",
    "SJU",
    "EIS",
    "SKB",
]
GATEWAYS: list[str] = ["NYC", "MIA", "CLT", "LON", "PAR", "AMS", "FRA"]

SHOWCASE_CORRIDORS: tuple[dict[str, str], ...] = (
    {
        "id": "nyc-dom",
        "origin": "NYC",
        "destination": "DOM",
        "title": "🗽 New York → Dominica",
        "badge": "Nonstop or Stitched",
    },
    {
        "id": "mia-dom",
        "origin": "MIA",
        "destination": "DOM",
        "title": "🏖️ Miami → Dominica",
        "badge": "Direct / Feeder",
    },
    {
        "id": "par-dom",
        "origin": "PAR",
        "destination": "DOM",
        "title": "🥐 Paris → Dominica",
        "badge": "Flight + Ferry",
    },
    {
        "id": "lon-dom",
        "origin": "LON",
        "destination": "DOM",
        "title": "🇬🇧 London → Dominica",
        "badge": "Stitched Flight",
    },
)

# --- FERRY CONFIGURATION (UN/LOCODE) ---
# Canonical IDs (The Database Truth): UN/LOCODEs physically distinguish Ferry Terminals from Airports.
PORT_ROSEAU = "DMROS"  # Roseau, Dominica
PORT_PTP = "GPPTP"  # Pointe à Pitre, Guadeloupe
PORT_FDF = "MQFDF"  # Fort de France, Martinique
PORT_CASTRIES = "LCCAS"  # Castries, St. Lucia

FERRY_TERMINAL_CODES: frozenset[str] = frozenset(
    {PORT_ROSEAU, PORT_PTP, PORT_FDF, PORT_CASTRIES}
)

# DB -> Website Input (What the FRS Express scraper submits in the search form)
DB_TO_SITE_OPTS: dict[str, list[str]] = {
    PORT_ROSEAU: ["DOM", "Dominique - Roseau", "Roseau", "Dominique", "Dominica"],
    PORT_PTP: [
        "PTP",
        "Guadeloupe - Pointe à Pitre",
        "Pointe a Pitre",
        "Pointe-à-Pitre",
        "Guadeloupe",
    ],
    PORT_FDF: [
        "FDF",
        "Martinique - Fort de France",
        "Fort de France",
        "Fort-de-France",
        "Martinique",
    ],
    PORT_CASTRIES: [
        "SLU",
        "Sainte Lucie - Castries",
        "Castries",
        "Sainte Lucie",
        "Saint Lucia",
        "St. Lucia",
    ],
}

# --- ROUTE STITCHING & CONNECTION CONSTRAINTS ---
MIN_CONNECT_FLIGHT_SECONDS: int = 3600  # 1 Hour: Minimum time to connect plane-to-plane
MIN_CONNECT_FERRY_SECONDS: int = (
    7200  # 2 Hours: Minimum time to connect plane-to-ferry or ferry-to-plane
)
MAX_CONNECT_SECONDS: int = (
    64800  # 18 Hours: Max layover time before we consider it two separate trips
)
SEARCH_WINDOW_DAYS: int = 4  # 4-day sliding window to capture overnight connections

# --- CACHE KEYS & TTLs (SECONDS) ---
CACHE_KEY_CONFIG_PREFIX: str = "prop_app_config_"
CACHE_KEY_LOCATIONS: str = "prop_locations_list"
CACHE_KEY_CARRIERS: str = "prop_carriers_list"
CACHE_KEY_DATES_PREFIX: str = "prop_dates_"
CACHE_KEY_SEARCH_PREFIX: str = "prop_search_"
CACHE_KEY_SEARCH_VERSION: str = "prop_cache_ver_search"
CACHE_TOKEN_HEX_LENGTH: int = 12
CACHE_TTL_REFERENCE: int = 3600  # 1 hour for locations and carriers
CACHE_TTL_AVAILABLE_DATES: int = 900  # 15 minutes for available dates
CACHE_TTL_SEARCH: int = 300  # 5 minutes for route search results
CACHE_TTL_VERSION: int = 60 * 60 * 24 * 30  # 30 days for cache namespace version token

# --- HTTP STATUS SETS ---
class CloudflareHTTPStatus(IntEnum):
    """Cloudflare-specific 52x origin error codes outside stdlib http.HTTPStatus."""

    UNKNOWN_ERROR = 520
    WEB_SERVER_IS_DOWN = 521
    CONNECTION_TIMED_OUT = 522
    ORIGIN_IS_UNREACHABLE = 523
    TIMEOUT_OCCURRED = 524
    SSL_HANDSHAKE_FAILED = 525
    INVALID_SSL_CERTIFICATE = 526


DUFFEL_SUCCESS_HTTP_STATUSES: frozenset[int] = frozenset(
    {
        HTTPStatus.OK,
        HTTPStatus.CREATED,
    }
)
TRANSIENT_SERVER_HTTP_STATUSES: frozenset[int] = frozenset(
    {
        HTTPStatus.INTERNAL_SERVER_ERROR,
        HTTPStatus.BAD_GATEWAY,
        HTTPStatus.SERVICE_UNAVAILABLE,
        HTTPStatus.GATEWAY_TIMEOUT,
    }
)
CLOUDFLARE_TRANSIENT_HTTP_STATUSES: frozenset[int] = frozenset(CloudflareHTTPStatus)
FERRY_RETRYABLE_HTTP_STATUSES: frozenset[int] = (
    frozenset({HTTPStatus.TOO_MANY_REQUESTS})
    | TRANSIENT_SERVER_HTTP_STATUSES
    | CLOUDFLARE_TRANSIENT_HTTP_STATUSES
)

# --- SCRAPER & DOMAIN DEFAULTS ---
DEFAULT_FERRY_DURATION_MINS: int = 120
DEFAULT_CURRENCY: str = "USD"
SOLD_OUT_LABEL: str = "Sold Out"
DUFFEL_DEFAULT_SEATS: int = 9
DUFFEL_PACING_DELAY_SECONDS: float = 0.5
DUFFEL_REQUEST_TIMEOUT_SECONDS: int = 30
DUFFEL_MAX_RETRIES: int = 3
DUFFEL_BASE_BACKOFF_SECONDS: float = 1.5
DUFFEL_MAX_RATE_LIMIT_WAIT_SECONDS: float = 120.0
DUFFEL_RESET_BUFFER_SECONDS: float = 1.0
UNIX_EPOCH_THRESHOLD_SECONDS: float = 1_000_000_000.0
FERRY_REQUEST_TIMEOUT_SECONDS: int = 20
FERRY_MAX_RETRIES: int = 3
FERRY_BASE_BACKOFF_SECONDS: float = 2.0
FERRY_MAX_BACKOFF_SECONDS: float = 30.0
FERRY_PACING_DELAY_SECONDS: float = 0.5
FERRY_SUBREQUEST_DELAY_SECONDS: float = 1.0
FERRY_ERROR_SNIPPET_LENGTH: int = 200
DISCORD_TIMEOUT_SECONDS: int = 5
MAX_ISSUE_NOTE_LENGTH: int = 1000
