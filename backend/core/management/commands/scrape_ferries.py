from collections import Counter
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from http import HTTPStatus
import logging
import random
import re
import time
from typing import Any, Mapping, Optional

from bs4 import BeautifulSoup
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone as django_timezone
import requests

from core.cache import invalidate_reference_cache
from core.constants import (
    DB_TO_SITE_OPTS,
    DEFAULT_FERRY_DURATION_MINS,
    FERRY_BASE_BACKOFF_SECONDS,
    FERRY_ERROR_SNIPPET_LENGTH,
    FERRY_MAX_BACKOFF_SECONDS,
    FERRY_MAX_RETRIES,
    FERRY_PACING_DELAY_SECONDS,
    FERRY_REQUEST_TIMEOUT_SECONDS,
    FERRY_RETRYABLE_HTTP_STATUSES,
    FERRY_SUBREQUEST_DELAY_SECONDS,
    PORT_CASTRIES,
    PORT_FDF,
    PORT_PTP,
    PORT_ROSEAU,
)
from core.models import Carrier, Location, Route, Sailing

logger = logging.getLogger(__name__)

FRENCH_MONTHS = {
    "jan": 1,
    "fév": 2,
    "fev": 2,
    "mar": 3,
    "avr": 4,
    "mai": 5,
    "juin": 6,
    "juil": 7,
    "aoû": 8,
    "aou": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "déc": 12,
    "dec": 12,
}


class Command(BaseCommand):
    help = (
        "FRS - Express Ferry Schedule Scraper: Extracts Exact Times, Durations & Prices"
    )

    def __init__(self) -> None:
        super().__init__()
        self.sailings_to_create: list[Sailing] = []

    def bootstrap_locations(self) -> None:
        """Ensure ferry terminals exist and are linked to their parent airports."""
        terminals = {
            PORT_ROSEAU: {
                "name": "Roseau Ferry Terminal",
                "city": "Roseau",
                "parent": "DOM",
            },
            PORT_PTP: {
                "name": "Bergevin Ferry Terminal",
                "city": "Guadeloupe",
                "parent": "PTP",
            },
            PORT_FDF: {
                "name": "Fort-de-France Ferry Terminal",
                "city": "Fort-de-France",
                "parent": "FDF",
            },
            PORT_CASTRIES: {
                "name": "Castries Ferry Terminal",
                "city": "St. Lucia",
                "parent": "SLU",
            },
        }

        for port_code, data in terminals.items():
            parent_loc, _ = Location.objects.get_or_create(
                code=data["parent"],
                defaults={"name": f"{data['parent']} Airport", "location_type": Location.LocationType.APT},
            )
            port_loc, _ = Location.objects.get_or_create(
                code=port_code,
                defaults={
                    "name": data["name"],
                    "city": data["city"],
                    "location_type": Location.LocationType.PRT,
                },
            )

            # Ensure the topological link exists for the Stitcher to find
            if port_loc.parent != parent_loc:
                port_loc.parent = parent_loc
                port_loc.save()

    @staticmethod
    def _sanitize_snippet(text: str) -> str:
        collapsed = " ".join(text.split())
        if len(collapsed) > FERRY_ERROR_SNIPPET_LENGTH:
            return f"{collapsed[:FERRY_ERROR_SNIPPET_LENGTH]}..."
        return collapsed

    @staticmethod
    def _parse_retry_after(
        headers: Mapping[str, str], now: Optional[datetime] = None
    ) -> Optional[float]:
        raw = next(
            (v for k, v in headers.items() if k.lower() == "retry-after"),
            None,
        )
        if not raw:
            return None
        value = raw.strip()
        try:
            seconds = float(value)
            if seconds >= 0:
                return min(seconds, FERRY_MAX_BACKOFF_SECONDS)
        except ValueError:
            pass
        try:
            reset_dt = parsedate_to_datetime(value)
            if reset_dt.tzinfo is None:
                reset_dt = reset_dt.replace(tzinfo=timezone.utc)
            now_utc = now or datetime.now(timezone.utc)
            delta = max(0.0, (reset_dt - now_utc).total_seconds())
            return min(delta, FERRY_MAX_BACKOFF_SECONDS)
        except (TypeError, ValueError, OverflowError):
            return None

    def fetch_page(
        self,
        session: requests.Session,
        url: str,
        params: dict[str, str],
        *,
        context: str,
        max_retries: int = FERRY_MAX_RETRIES,
    ) -> tuple[Optional[requests.Response], Optional[str]]:
        """Fetch an FRS-Express HTML page with status logging and bounded retry on transient failures."""
        for attempt in range(max_retries + 1):
            try:
                resp = session.get(
                    url, params=params, timeout=FERRY_REQUEST_TIMEOUT_SECONDS
                )
                if resp.status_code == HTTPStatus.OK:
                    resp.encoding = "utf-8"
                    return resp, None

                status_label = f"HTTP {resp.status_code}"
                snippet = self._sanitize_snippet(getattr(resp, "text", "") or "")
                snippet_display = snippet or "empty body"

                if resp.status_code in FERRY_RETRYABLE_HTTP_STATUSES:
                    if attempt < max_retries:
                        retry_after = self._parse_retry_after(resp.headers)
                        wait_time = (
                            retry_after
                            if retry_after is not None
                            else min(
                                (FERRY_BASE_BACKOFF_SECONDS * (2**attempt))
                                + random.uniform(0.1, 0.5),
                                FERRY_MAX_BACKOFF_SECONDS,
                            )
                        )
                        logger.warning(
                            "Ferry request %s returned %s (%s). Retrying in %.1fs (attempt %d/%d)...",
                            context,
                            status_label,
                            snippet_display,
                            wait_time,
                            attempt + 1,
                            max_retries,
                        )
                        time.sleep(wait_time)
                        continue
                    logger.error(
                        "Ferry request %s failed after %d retries with %s (%s).",
                        context,
                        max_retries,
                        status_label,
                        snippet_display,
                    )
                    return None, status_label

                logger.error(
                    "Ferry request %s failed with non-retryable %s (%s).",
                    context,
                    status_label,
                    snippet_display,
                )
                return None, status_label
            except requests.RequestException as exc:
                err_label = exc.__class__.__name__
                if attempt < max_retries:
                    wait_time = min(
                        (FERRY_BASE_BACKOFF_SECONDS * (2**attempt))
                        + random.uniform(0.1, 0.5),
                        FERRY_MAX_BACKOFF_SECONDS,
                    )
                    logger.warning(
                        "Ferry request %s raised %s: %s. Retrying in %.1fs (attempt %d/%d)...",
                        context,
                        err_label,
                        exc,
                        wait_time,
                        attempt + 1,
                        max_retries,
                    )
                    time.sleep(wait_time)
                    continue
                logger.error(
                    "Ferry request %s failed after %d retries (%s: %s).",
                    context,
                    max_retries,
                    err_label,
                    exc,
                )
                return None, err_label

        return None, "UnknownError"

    def handle(self, *args: Any, **kwargs: Any) -> None:
        self.stdout.write("🚢 Initializing FRS-Express Ferry Schedule Scraper...")
        self.sailings_to_create = []

        # 1. Guarantee DB Dependencies Exist
        self.bootstrap_locations()

        today = django_timezone.localdate()
        base_routes = [
            (PORT_PTP, PORT_ROSEAU),
            (PORT_FDF, PORT_ROSEAU),
            (PORT_CASTRIES, PORT_ROSEAU),
        ]
        final_routes = []
        for start, end in base_routes:
            final_routes.append((start, end))
            final_routes.append((end, start))

        BASE_URL = "https://goexpress-b2c.frs-express.com/B2C_2018/"
        session = requests.Session()
        session.headers.update(
            {
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
                "Referer": "https://www.frs-express.com/",
                "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
            }
        )

        carrier, _ = Carrier.objects.get_or_create(
            code="LXI",
            defaults={
                "name": "L'Express des Iles",
                "carrier_type": Carrier.CarrierType.SEA,
                "website": "https://www.frs-express.com",
            },
        )

        check_intervals = [0, 7, 14]
        start_date_base = today + timedelta(days=1)
        saw_response = False
        request_errors = 0
        error_counts: Counter[str] = Counter()

        for origin_code, dest_code in final_routes:
            logger.info(f"Checking Route: {origin_code} -> {dest_code}")

            loc_origin = Location.objects.get(code=origin_code)
            loc_dest = Location.objects.get(code=dest_code)

            route_obj, _ = Route.objects.get_or_create(
                origin=loc_origin,
                destination=loc_dest,
                carrier=carrier,
                defaults={"is_active": True},
            )

            processed_dates = set()

            for days_offset in check_intervals:
                check_date = start_date_base + timedelta(days=days_offset)
                date_str = check_date.strftime("%d/%m/%Y")
                params = {
                    "aller": "AS",
                    "depart": DB_TO_SITE_OPTS[origin_code][0],
                    "arrivee": DB_TO_SITE_OPTS[dest_code][0],
                    "date_aller": date_str,
                    "adultes": "1",
                    "enfants": "0",
                }
                context = f"{origin_code}->{dest_code} ({date_str})"

                try:
                    resp, err_label = self.fetch_page(
                        session, BASE_URL, params, context=context
                    )
                    if resp is None:
                        request_errors += 1
                        if err_label:
                            error_counts[err_label] += 1
                        time.sleep(FERRY_PACING_DELAY_SECONDS)
                        continue
                    saw_response = True
                    soup = BeautifulSoup(resp.content, "html.parser")

                    valid_dates_in_week: list[tuple[date, str]] = []
                    for btn in soup.find_all("button"):
                        if "à partir de" in btn.get_text():
                            p_tags = btn.find_all("p")
                            if len(p_tags) >= 3:
                                parsed_date = self.parse_french_date(
                                    p_tags[0].get_text(strip=True)
                                )
                                price_text = p_tags[2].get_text(strip=True)
                                if parsed_date and any(c.isdigit() for c in price_text):
                                    valid_dates_in_week.append(
                                        (parsed_date, price_text)
                                    )

                    for target_date, day_price in valid_dates_in_week:
                        if target_date in processed_dates:
                            continue

                        is_current_page = False
                        header_div = soup.find(string=re.compile("DATE DEPART"))
                        if (
                            header_div
                            and self.parse_french_date(str(header_div)) == target_date
                        ):
                            is_current_page = True

                        target_soup = soup
                        if not is_current_page:
                            sub_params = params.copy()
                            sub_params["date_aller"] = target_date.strftime("%d/%m/%Y")
                            sub_context = (
                                f"{origin_code}->{dest_code} "
                                f"({sub_params['date_aller']} detail)"
                            )
                            sub_resp, sub_err = self.fetch_page(
                                session, BASE_URL, sub_params, context=sub_context
                            )
                            if sub_resp is None:
                                request_errors += 1
                                if sub_err:
                                    error_counts[sub_err] += 1
                                continue
                            target_soup = BeautifulSoup(sub_resp.content, "html.parser")

                        self.parse_daily_schedule(
                            target_soup, route_obj, target_date, day_price
                        )
                        processed_dates.add(target_date)
                        time.sleep(FERRY_SUBREQUEST_DELAY_SECONDS)

                    time.sleep(FERRY_PACING_DELAY_SECONDS)

                except Exception as e:
                    request_errors += 1
                    error_counts[e.__class__.__name__] += 1
                    logger.error(f"Scrape Error on {context}: {e}")

        if request_errors > 0 and not saw_response:
            error_summary = ", ".join(
                f"{label} x{count}" for label, count in error_counts.most_common()
            )
            detail = f": {error_summary}" if error_summary else ""
            raise CommandError(
                f"All ferry schedule requests failed ({request_errors} errors{detail})."
            )

        # Atomic commit logic for safety
        # We use transaction.atomic() to ensure that clearing out old sailings 
        # and inserting the newly scraped ones happens as a single unit of work.
        # If the bulk_create fails, the delete is rolled back, preventing the 
        # database from ending up in an empty, inconsistent state.
        if self.sailings_to_create:
            try:
                with transaction.atomic():
                    deleted_count, _ = Sailing.objects.all().delete()
                    self.stdout.write(f"🗑️ Cleared {deleted_count} upcoming sailings.")
                    Sailing.objects.bulk_create(self.sailings_to_create)
                    self.stdout.write(
                        self.style.SUCCESS(
                            f"✨ Successfully saved {len(self.sailings_to_create)} sailings!"
                        )
                    )
                invalidate_reference_cache()
            except Exception as e:
                self.stdout.write(
                    self.style.ERROR(
                        f"❌ Database commit failed. Rolling back. Error: {e}"
                    )
                )
                raise CommandError(f"Database commit failed: {e}") from e
        else:
            self.stdout.write(
                self.style.WARNING("⚠️ No sailings found. Database was left untouched.")
            )

    def parse_daily_schedule(
        self, soup: BeautifulSoup, route_obj: Route, date_obj: date, price_text: str
    ) -> None:
        """
        Parses the daily ferry schedule from the BeautifulSoup DOM.
        
        The target website's HTML is heavily nested and lacks semantic class names 
        for departure and arrival times. To reliably find the times associated with a 
        specific trip, we first locate the node containing the text 'Durée du voyage' 
        (Trip Duration). We then traverse up the DOM tree (parent by parent, up to 8 levels deep) 
        until we find a container that holds at least two <time> tags. The first tag is assumed 
        to be the departure time, and the second is the arrival time.
        """
        try:
            duration_nodes = soup.find_all(string=re.compile("Durée du voyage"))
            if not duration_nodes:
                self.fallback_parse_times(soup, route_obj, date_obj, price_text)
                return

            for dur_node in duration_nodes:
                container = dur_node.parent
                times = []
                depth = 0
                while depth < 8 and container:
                    times = container.find_all("time")
                    if len(times) >= 2:
                        break
                    container = container.parent
                    depth += 1

                if len(times) >= 2:
                    dep_time = times[0].get_text(strip=True)
                    arr_time = times[1].get_text(strip=True)
                    duration_mins = DEFAULT_FERRY_DURATION_MINS
                    if match := re.search(r"(\d+)h(\d+)", dur_node.strip()):
                        duration_mins = (int(match.group(1)) * 60) + int(match.group(2))

                    self.sailings_to_create.append(
                        Sailing(
                            route=route_obj,
                            date=date_obj,
                            departure_time=dep_time,
                            arrival_time=arr_time,
                            duration_minutes=duration_mins,
                            price_text=price_text,
                        )
                    )
        except Exception as e:
            logger.error(f"Parse Error on {date_obj}: {e}")

    def fallback_parse_times(
        self, soup: BeautifulSoup, route_obj: Route, date_obj: date, price_text: str
    ) -> None:
        times = soup.find_all("time")
        for i in range(0, len(times), 2):
            if i + 1 < len(times):
                self.sailings_to_create.append(
                    Sailing(
                        route=route_obj,
                        date=date_obj,
                        departure_time=times[i].get_text(strip=True),
                        arrival_time=times[i + 1].get_text(strip=True),
                        duration_minutes=DEFAULT_FERRY_DURATION_MINS,
                        price_text=price_text,
                    )
                )

    def parse_french_date(self, date_str: str | None) -> Optional[date]:
        if not date_str:
            return None
        try:
            parts = (
                date_str.lower()
                .replace(".", "")
                .replace(":", "")
                .replace("date depart", "")
                .strip()
                .split()
            )
            day, month_idx = next(
                ((int(p), i + 1) for i, p in enumerate(parts) if p.isdigit()),
                (None, -1),
            )
            if not day or month_idx >= len(parts):
                return None

            month_str = parts[month_idx]
            month = 1
            for k in sorted(FRENCH_MONTHS.keys(), key=len, reverse=True):
                if month_str.startswith(k):
                    month = FRENCH_MONTHS[k]
                    break
            today = django_timezone.localdate()
            year = today.year + 1 if month < today.month - 2 else today.year
            return datetime(year, month, day).date()
        except (ValueError, TypeError, IndexError):
            return None
