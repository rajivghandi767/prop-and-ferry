from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from http import HTTPStatus
import logging
import os
import random
import re
import time
from typing import Any, Mapping

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone as django_timezone
import requests

from core.cache import invalidate_reference_cache
from core.constants import (
    DEFAULT_CURRENCY,
    DUFFEL_BASE_BACKOFF_SECONDS,
    DUFFEL_DEFAULT_SEATS,
    DUFFEL_MAX_RATE_LIMIT_WAIT_SECONDS,
    DUFFEL_MAX_RETRIES,
    DUFFEL_PACING_DELAY_SECONDS,
    DUFFEL_REQUEST_TIMEOUT_SECONDS,
    DUFFEL_RESET_BUFFER_SECONDS,
    DUFFEL_SUCCESS_HTTP_STATUSES,
    SOLD_OUT_LABEL,
    TRANSIENT_SERVER_HTTP_STATUSES,
    UNIX_EPOCH_THRESHOLD_SECONDS,
)
from core.models import Carrier, FlightInstance, Location, Route

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Fetches strictly DOM-centric flight routes via Duffel API for a bi-weekly 7-day rolling window."
    api_calls = 0
    failed_requests = 0

    @staticmethod
    def _get_header(headers: Mapping[str, str], target_name: str) -> str | None:
        target_lower = target_name.lower()
        for key, value in headers.items():
            if (
                isinstance(key, str)
                and isinstance(value, str)
                and key.lower() == target_lower
            ):
                return value
        return None

    @classmethod
    def _parse_rate_limit_wait(
        cls,
        headers: Mapping[str, str],
        now: datetime | None = None,
    ) -> float | None:
        """
        Compute seconds to wait from `Retry-After` or Duffel's `ratelimit-reset` header.

        Supports:
        - Numeric relative seconds in `Retry-After` (exact value, capped)
        - RFC 2616 / RFC 2822 HTTP-date strings (e.g. `Wed, 09 Dec 2026 07:32:00 GMT`)
        - Numeric Unix epoch timestamps or delta seconds in `ratelimit-reset`
        """
        now_utc = now or datetime.now(timezone.utc)

        retry_after = cls._get_header(headers, "Retry-After")
        if retry_after:
            raw = retry_after.strip()
            try:
                seconds = float(raw)
                if seconds >= 0:
                    return min(seconds, DUFFEL_MAX_RATE_LIMIT_WAIT_SECONDS)
            except ValueError:
                pass
            try:
                reset_dt = parsedate_to_datetime(raw)
                if reset_dt.tzinfo is None:
                    reset_dt = reset_dt.replace(tzinfo=timezone.utc)
                delta = max(0.0, (reset_dt - now_utc).total_seconds())
                return min(
                    delta + DUFFEL_RESET_BUFFER_SECONDS,
                    DUFFEL_MAX_RATE_LIMIT_WAIT_SECONDS,
                )
            except (TypeError, ValueError, OverflowError):
                pass

        ratelimit_reset = cls._get_header(headers, "ratelimit-reset")
        if ratelimit_reset:
            raw = ratelimit_reset.strip()
            try:
                numeric_val = float(raw)
                if numeric_val > UNIX_EPOCH_THRESHOLD_SECONDS:
                    delta = max(0.0, numeric_val - now_utc.timestamp())
                    return min(
                        delta + DUFFEL_RESET_BUFFER_SECONDS,
                        DUFFEL_MAX_RATE_LIMIT_WAIT_SECONDS,
                    )
                if numeric_val >= 0:
                    return min(
                        numeric_val + DUFFEL_RESET_BUFFER_SECONDS,
                        DUFFEL_MAX_RATE_LIMIT_WAIT_SECONDS,
                    )
            except ValueError:
                pass
            try:
                reset_dt = parsedate_to_datetime(raw)
                if reset_dt.tzinfo is None:
                    reset_dt = reset_dt.replace(tzinfo=timezone.utc)
                delta = max(0.0, (reset_dt - now_utc).total_seconds())
                return min(
                    delta + DUFFEL_RESET_BUFFER_SECONDS,
                    DUFFEL_MAX_RATE_LIMIT_WAIT_SECONDS,
                )
            except (TypeError, ValueError, OverflowError):
                pass

        return None

    def _pace_after_response(self, headers: Mapping[str, str]) -> None:
        """Sleep baseline pacing delay, or wait for window reset when quota hits zero."""
        remaining_raw = self._get_header(headers, "ratelimit-remaining")
        if remaining_raw is not None:
            try:
                remaining = int(remaining_raw.strip())
            except ValueError:
                remaining = -1
            if remaining == 0:
                reset_wait = self._parse_rate_limit_wait(headers)
                if reset_wait is not None and reset_wait > DUFFEL_PACING_DELAY_SECONDS:
                    logger.info(
                        "Duffel ratelimit-remaining reached 0; proactively waiting %.1fs until window reset...",
                        reset_wait,
                    )
                    time.sleep(reset_wait)
                    return

        time.sleep(DUFFEL_PACING_DELAY_SECONDS)

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--days",
            type=int,
            help="Override number of forecast days to fetch (defaults to bi-weekly Wed/Sun schedule)",
        )

    def get_target_dates(
        self, today: date, days_override: int | None = None
    ) -> list[str]:
        """
        Determines the rolling forecast window based on execution day:
        - Wednesday (weekday 2): Thursday, Friday, Saturday, Sunday (4 days)
        - Sunday (weekday 6): Monday, Tuesday, Wednesday (3 days)
        - Fallback/Manual: next 4 days
        """
        if days_override:
            num_days = days_override
        elif today.weekday() == 2:  # Wednesday
            num_days = 4
        elif today.weekday() == 6:  # Sunday
            num_days = 3
        else:
            num_days = 4

        return [
            (today + timedelta(days=i)).strftime("%Y-%m-%d")
            for i in range(1, num_days + 1)
        ]

    def get_duffel_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {os.getenv('DUFFEL_ACCESS_TOKEN')}",
            "Duffel-Version": "v2",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def parse_duration(self, iso_str: str | None) -> int:
        if not iso_str:
            return 0
        hours = int(match.group(1)) if (match := re.search(r"(\d+)H", iso_str)) else 0
        minutes = int(match.group(1)) if (match := re.search(r"(\d+)M", iso_str)) else 0
        return (hours * 60) + minutes

    def fetch_and_save(
        self,
        origin: str,
        dest: str,
        date_str: str,
        max_retries: int = DUFFEL_MAX_RETRIES,
    ) -> bool:
        target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        self.stdout.write(
            f"[API Calls: {self.api_calls + 1}] 🔎 Duffel: {origin}->{dest} on {date_str}",
            ending="\r",
        )

        self.api_calls += 1
        payload = {
            "data": {
                "slices": [
                    {"origin": origin, "destination": dest, "departure_date": date_str}
                ],
                "passengers": [{"type": "adult"}],
                "max_connections": 0,
            }
        }

        response_data: dict[str, Any] = {}
        response_headers: Mapping[str, str] = {}
        success = False

        for attempt in range(max_retries + 1):
            try:
                res = requests.post(
                    "https://api.duffel.com/air/offer_requests",
                    json=payload,
                    headers=self.get_duffel_headers(),
                    timeout=DUFFEL_REQUEST_TIMEOUT_SECONDS,
                )
                if res.status_code == HTTPStatus.TOO_MANY_REQUESTS:
                    if attempt < max_retries:
                        parsed_wait = self._parse_rate_limit_wait(res.headers)
                        wait_time = (
                            parsed_wait
                            if parsed_wait is not None
                            else (DUFFEL_BASE_BACKOFF_SECONDS * (2**attempt))
                            + random.uniform(0.1, 0.5)
                        )
                        logger.warning(
                            "HTTP %d Rate limited for %s->%s. Waiting %.1fs (attempt %d/%d)...",
                            HTTPStatus.TOO_MANY_REQUESTS,
                            origin,
                            dest,
                            wait_time,
                            attempt + 1,
                            max_retries,
                        )
                        time.sleep(wait_time)
                        continue
                    self.failed_requests += 1
                    logger.error(
                        "Exceeded max retries (%d) for %s->%s on %s due to rate limiting (HTTP %d).",
                        max_retries,
                        origin,
                        dest,
                        date_str,
                        HTTPStatus.TOO_MANY_REQUESTS,
                    )
                    return False

                if res.status_code in TRANSIENT_SERVER_HTTP_STATUSES:
                    if attempt < max_retries:
                        wait_time = (
                            DUFFEL_BASE_BACKOFF_SECONDS * (2**attempt)
                        ) + random.uniform(0.1, 0.5)
                        logger.warning(
                            "Duffel transient HTTP %d for %s->%s on %s. Retrying in %.1fs (attempt %d/%d)...",
                            res.status_code,
                            origin,
                            dest,
                            date_str,
                            wait_time,
                            attempt + 1,
                            max_retries,
                        )
                        time.sleep(wait_time)
                        continue
                    self.failed_requests += 1
                    logger.error(
                        "Duffel request failed after %d retries with status %d: %s",
                        max_retries,
                        res.status_code,
                        res.text,
                    )
                    return False

                if res.status_code not in DUFFEL_SUCCESS_HTTP_STATUSES:
                    self.failed_requests += 1
                    logger.error(
                        "Duffel request failed with status %d: %s",
                        res.status_code,
                        res.text,
                    )
                    return False

                response_data = res.json().get("data", {})
                response_headers = res.headers
                success = True
                break
            except requests.RequestException as e:
                if attempt < max_retries:
                    wait_time = (
                        DUFFEL_BASE_BACKOFF_SECONDS * (2**attempt)
                    ) + random.uniform(0.1, 0.5)
                    logger.warning(
                        "Duffel request error for %s->%s on %s (%s). Retrying in %.1fs (attempt %d/%d)...",
                        origin,
                        dest,
                        date_str,
                        e,
                        wait_time,
                        attempt + 1,
                        max_retries,
                    )
                    time.sleep(wait_time)
                    continue
                self.failed_requests += 1
                logger.error(
                    "Duffel request failed after %d retries for %s->%s on %s: %s",
                    max_retries,
                    origin,
                    dest,
                    date_str,
                    e,
                )
                return False
            except Exception as e:
                self.failed_requests += 1
                logger.error("Request failed: %s", e)
                return False

        if not success:
            return False

        # Guaranteed baseline pacing delay, or proactive window-reset wait when quota hits zero
        self._pace_after_response(response_headers)

        offers = response_data.get("offers", [])

        # Overwrite logic: Drops existing records for this day to account for airline cancellations
        orig_loc = Location.objects.filter(code=origin).first()
        dest_loc = Location.objects.filter(code=dest).first()
        orig_codes = orig_loc.resolve_aliases() if orig_loc else [origin]
        dest_codes = dest_loc.resolve_aliases() if dest_loc else [dest]

        FlightInstance.objects.filter(
            route__origin__code__in=orig_codes,
            route__destination__code__in=dest_codes,
            date=target_date,
        ).delete()

        if not offers:
            # If Duffel returned 0 live offers, check if an active verified Route operates on this weekday
            found_day = str(target_date.isoweekday())
            known_routes = Route.objects.filter(
                origin__code__in=orig_codes,
                destination__code__in=dest_codes,
                is_active=True,
                days_of_operation__contains=found_day,
            )
            if known_routes.exists():
                for r in known_routes:
                    FlightInstance.objects.update_or_create(
                        route=r,
                        date=target_date,
                        defaults={
                            "price_amount": None,
                            "currency": DEFAULT_CURRENCY,
                            "available_seats": 0,
                            "cabin_class": SOLD_OUT_LABEL,
                        },
                    )
                return True
            return False

        for offer in offers:
            price = offer.get("total_amount")
            currency = offer.get("total_currency")
            seats = DUFFEL_DEFAULT_SEATS  # Standardized availability assumption for the Stitcher

            for slice_obj in offer.get("slices", []):
                segments = slice_obj.get("segments", [])
                if len(segments) == 1:
                    cabin = (
                        segments[0]
                        .get("passengers", [{}])[0]
                        .get("cabin_class", "economy")
                    )
                    self._process_segment(
                        segments[0], date_str, price, currency, seats, cabin
                    )

        return True

    def _process_segment(
        self,
        segment: dict[str, Any],
        date_str: str,
        price: str,
        currency: str,
        seats: int,
        cabin: str,
    ) -> None:
        # 1. Safely handle null JSON objects by falling back to {}
        op_carrier = segment.get("operating_carrier") or {}
        mkt_carrier = segment.get("marketing_carrier") or {}
        aircraft_data = segment.get("aircraft") or {}

        # 2. Safely extract codes
        carrier_code = op_carrier.get("iata_code") or mkt_carrier.get(
            "iata_code", "UNK"
        )
        dep_code = segment["origin"]["iata_code"]
        arr_code = segment["destination"]["iata_code"]

        carrier, _ = Carrier.objects.get_or_create(
            code=carrier_code,
            defaults={
                "name": op_carrier.get("name", f"Airline {carrier_code}"),
                "carrier_type": Carrier.CarrierType.AIR,
            },
        )
        loc_dep, _ = Location.objects.get_or_create(
            code=dep_code, defaults={"name": dep_code}
        )
        loc_arr, _ = Location.objects.get_or_create(
            code=arr_code, defaults={"name": arr_code}
        )

        dep_time = segment["departing_at"].split("T")[1][:5]
        arr_time = segment["arriving_at"].split("T")[1][:5]
        flight_num = segment.get("operating_carrier_flight_number") or segment.get(
            "marketing_carrier_flight_number", ""
        )

        route, _ = Route.objects.update_or_create(
            origin=loc_dep,
            destination=loc_arr,
            carrier=carrier,
            departure_time=dep_time,
            defaults={
                "is_active": True,
                "duration_minutes": self.parse_duration(segment.get("duration")),
                "arrival_time": arr_time,
                "flight_number": f"{carrier_code} {flight_num}".strip(),
                "aircraft_type": aircraft_data.get("iata_code", ""),
            },
        )

        found_day = str(datetime.strptime(date_str, "%Y-%m-%d").isoweekday())
        current_days = route.days_of_operation or ""
        if found_day not in current_days:
            route.days_of_operation = "".join(sorted(current_days + found_day))
            route.save()

        date_obj = datetime.strptime(date_str, "%Y-%m-%d").date()
        FlightInstance.objects.update_or_create(
            route=route,
            date=date_obj,
            defaults={
                "price_amount": price,
                "currency": currency,
                "available_seats": seats,
                "cabin_class": cabin,
            },
        )

    def handle(self, *args: Any, **kwargs: Any) -> None:
        self.stdout.write("✈️  Initializing Global Micro-Network Duffel Scraper...")
        self.api_calls = 0
        self.failed_requests = 0

        if not os.getenv("DUFFEL_ACCESS_TOKEN"):
            self.stdout.write(
                self.style.ERROR("❌ Missing DUFFEL_ACCESS_TOKEN in environment.")
            )
            raise CommandError("Missing DUFFEL_ACCESS_TOKEN in environment.")

        today = django_timezone.localdate()
        deleted_flights, _ = FlightInstance.objects.filter(date__lt=today).delete()
        if deleted_flights:
            self.stdout.write(f"🧹 Pruned {deleted_flights} past flight instances.")

        days_override = kwargs.get("days")
        target_dates = self.get_target_dates(today, days_override=days_override)
        self.stdout.write(
            self.style.WARNING(
                f"\n--- TARGET ROLLING FORECAST ({len(target_dates)} DAYS): {', '.join(target_dates)} ---"
            )
        )

        # EIS pruned: interCaribbean Airways is not supported on Duffel NDC
        flight_hubs = ["ANU", "BGI", "SXM", "SJU", "SKB"]

        GATEWAY_ROUTES = {
            "MIA": ["SJU", "SXM", "SKB", "BGI", "FDF", "PTP"],
            "NYC": ["BGI", "ANU", "UVF", "SJU", "SXM", "SKB"],
            "CLT": ["ANU", "BGI", "UVF", "SJU", "SXM", "SKB"],
            "LON": ["ANU", "BGI", "SKB"],
            "PAR": ["PTP", "FDF"],
            "AMS": ["SXM"],
            "FRA": ["BGI"],
        }

        for date_str in target_dates:
            self.stdout.write(
                self.style.WARNING(f"\n--- Ingesting Schedule for {date_str} ---")
            )
            target_dt = datetime.strptime(date_str, "%Y-%m-%d").date()
            is_wed_or_sat = target_dt.isoweekday() in (3, 6)

            # 1. Direct Non-Stop Trunks to Dominica
            if is_wed_or_sat:
                # United Airlines operates EWR <-> DOM nonstop on Wednesdays and Saturdays
                self.fetch_and_save("EWR", "DOM", date_str)
                self.fetch_and_save("DOM", "EWR", date_str)

            # American Airlines operates MIA <-> DOM
            self.fetch_and_save("MIA", "DOM", date_str)
            self.fetch_and_save("DOM", "MIA", date_str)

            # 2. Regional Island Feeders into and out of Dominica
            for hub in flight_hubs:
                self.fetch_and_save(hub, "DOM", date_str)
                self.fetch_and_save("DOM", hub, date_str)

            # 3. International Gateway Feeder Corridors
            for gateway, valid_hubs in GATEWAY_ROUTES.items():
                for hub in valid_hubs:
                    self.fetch_and_save(gateway, hub, date_str)
                    if gateway in ("PAR", "LON"):
                        self.fetch_and_save(hub, gateway, date_str)

        if self.failed_requests > 0:
            logger.warning(
                "Duffel scrape completed with %d failed request(s) out of %d API calls.",
                self.failed_requests,
                self.api_calls,
            )

        invalidate_reference_cache()
        self.stdout.write(
            self.style.SUCCESS(
                f"\n✨ DONE! Total usage: {self.api_calls} Duffel calls."
            )
        )
