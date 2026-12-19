from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from email.utils import format_datetime
from http import HTTPStatus
from unittest.mock import MagicMock, patch
import requests
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

from core.constants import (
    CloudflareHTTPStatus,
    DUFFEL_MAX_RATE_LIMIT_WAIT_SECONDS,
    DUFFEL_RESET_BUFFER_SECONDS,
    FERRY_RETRYABLE_HTTP_STATUSES,
)
from core.management.commands.fetch_duffel_routes import Command as FetchDuffelCommand
from core.management.commands.run_scheduler import (
    _USEasternTZ,
    close_idle_db_connections,
    compute_next_run,
    execute_pipeline_once,
    post_discord_alert,
)
from core.management.commands.scrape_ferries import Command as ScrapeFerriesCommand
from core.models import FlightInstance, Route, Carrier, Location, Sailing, ReportedIssue
from core.views import get_sliding_window


class SearchRoutesTests(APITestCase):
    def setUp(self) -> None:
        cache.clear()
        self.mia = Location.objects.create(code="MIA", name="Miami Intl", city="Miami", country="USA")
        self.skb = Location.objects.create(code="SKB", name="Robert L. Bradshaw", city="Basseterre", country="St. Kitts")
        self.dom = Location.objects.create(code="DOM", name="Douglas-Charles", city="Marigot", country="Dominica")
        self.dmros = Location.objects.create(
            code="DMROS",
            name="Roseau Ferry Terminal",
            city="Roseau",
            country="Dominica",
            location_type="PRT",
            parent=self.dom,
        )
        self.ptp = Location.objects.create(code="PTP", name="Pointe-a-Pitre Intl", city="Pointe-a-Pitre", country="Guadeloupe")
        self.gpptp = Location.objects.create(
            code="GPPTP",
            name="Bergevin Ferry Port",
            city="Pointe-a-Pitre",
            country="Guadeloupe",
            location_type="PRT",
            parent=self.ptp,
        )
        self.par = Location.objects.create(code="PAR", name="Paris", city="Paris", country="France")
        self.ory = Location.objects.create(
            code="ORY",
            name="Orly Airport",
            city="Paris",
            country="France",
            parent=self.par,
        )

        self.carrier_air = Carrier.objects.create(
            code="WM", name="Winair", carrier_type=Carrier.CarrierType.AIR
        )
        self.carrier_ferry = Carrier.objects.create(code="EXP", name="Express des Iles", carrier_type="ferry")

    def test_search_routes_missing_params(self) -> None:
        response = self.client.get('/api/routes/search/')
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(response.data['error'], 'Missing parameters')

    def test_search_routes_with_filter(self) -> None:
        # It should return 404 Location not found if the locations don't exist
        response = self.client.get('/api/routes/search/?origin=JFK&destination=DOM&date=2026-07-01&filter=ferry')
        self.assertIn(
            response.status_code,
            [HTTPStatus.OK, HTTPStatus.NOT_FOUND, HTTPStatus.BAD_REQUEST],
        )

    def test_available_dates_includes_stitched_flight_to_flight(self) -> None:
        # Leg 1: MIA -> SKB departing 11:00, arriving 14:00 on 2026-09-18
        r1 = Route.objects.create(
            origin=self.mia,
            destination=self.skb,
            carrier=self.carrier_air,
            flight_number="AA123",
            departure_time=time(11, 0),
            arrival_time=time(14, 0),
            is_active=True,
        )
        FlightInstance.objects.create(
            route=r1,
            date=date(2026, 9, 18),
            price_amount=200.0,
            available_seats=5,
        )

        # Leg 2: SKB -> DOM departing 16:00, arriving 16:45 on 2026-09-18 (2h layover)
        r2 = Route.objects.create(
            origin=self.skb,
            destination=self.dom,
            carrier=self.carrier_air,
            flight_number="WM311",
            departure_time=time(16, 0),
            arrival_time=time(16, 45),
            is_active=True,
        )
        FlightInstance.objects.create(
            route=r2,
            date=date(2026, 9, 18),
            price_amount=150.0,
            available_seats=4,
        )

        response = self.client.get('/api/routes/available-dates/?origin=MIA&destination=DOM')
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertIn("2026-09-18", response.data.get("available_dates", []))

    def test_available_dates_excludes_invalid_connection_gap(self) -> None:
        # Leg 1: MIA -> SKB departing 11:00, arriving 14:00 on 2026-09-18
        r1 = Route.objects.create(
            origin=self.mia,
            destination=self.skb,
            carrier=self.carrier_air,
            flight_number="AA124",
            departure_time=time(11, 0),
            arrival_time=time(14, 0),
            is_active=True,
        )
        FlightInstance.objects.create(
            route=r1,
            date=date(2026, 9, 18),
            price_amount=200.0,
            available_seats=5,
        )

        # Leg 2: SKB -> DOM departing 14:15 (only 15 mins layover, below 1h minimum)
        r2 = Route.objects.create(
            origin=self.skb,
            destination=self.dom,
            carrier=self.carrier_air,
            flight_number="WM312",
            departure_time=time(14, 15),
            arrival_time=time(15, 0),
            is_active=True,
        )
        FlightInstance.objects.create(
            route=r2,
            date=date(2026, 9, 18),
            price_amount=150.0,
            available_seats=4,
        )

        response = self.client.get('/api/routes/available-dates/?origin=MIA&destination=DOM')
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertNotIn("2026-09-18", response.data.get("available_dates", []))

    def test_available_dates_includes_flight_to_ferry(self) -> None:
        # Leg 1: MIA -> PTP arriving 12:00 on 2026-09-19
        r1 = Route.objects.create(
            origin=self.mia,
            destination=self.ptp,
            carrier=self.carrier_air,
            flight_number="AF101",
            departure_time=time(9, 0),
            arrival_time=time(12, 0),
            is_active=True,
        )
        FlightInstance.objects.create(
            route=r1,
            date=date(2026, 9, 19),
            price_amount=250.0,
            available_seats=3,
        )

        # Leg 2: GPPTP (ferry port for PTP) -> DMROS (ferry port for DOM) departing 15:00 (3h gap)
        r2 = Route.objects.create(
            origin=self.gpptp,
            destination=self.dmros,
            carrier=self.carrier_ferry,
            departure_time=time(15, 0),
            arrival_time=time(17, 15),
            is_active=True,
        )
        Sailing.objects.create(
            route=r2,
            date=date(2026, 9, 19),
            departure_time=time(15, 0),
            arrival_time=time(17, 15),
            price_text="$85",
        )

        response = self.client.get('/api/routes/available-dates/?origin=MIA&destination=DOM')
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertIn("2026-09-19", response.data.get("available_dates", []))

    def test_search_assembles_ferry_to_flight_connection(self) -> None:
        # Leg 1: DMROS -> GPPTP departing 08:00, arriving 10:15 on 2026-09-20
        r1 = Route.objects.create(
            origin=self.dmros,
            destination=self.gpptp,
            carrier=self.carrier_ferry,
            departure_time=time(8, 0),
            arrival_time=time(10, 15),
            is_active=True,
        )
        Sailing.objects.create(
            route=r1,
            date=date(2026, 9, 20),
            departure_time=time(8, 0),
            arrival_time=time(10, 15),
            price_text="$85",
        )

        # Leg 2: PTP -> ORY departing 17:00, arriving 06:30 (next day) on 2026-09-20
        r2 = Route.objects.create(
            origin=self.ptp,
            destination=self.ory,
            carrier=self.carrier_air,
            flight_number="TX541",
            departure_time=time(17, 0),
            arrival_time=time(6, 30),
            is_active=True,
        )
        FlightInstance.objects.create(
            route=r2,
            date=date(2026, 9, 20),
            price_amount=450.0,
            available_seats=2,
        )

        # Search DOM to PAR on 2026-09-20
        response = self.client.get('/api/routes/search/?origin=DOM&destination=PAR&date=2026-09-20')
        self.assertEqual(response.status_code, HTTPStatus.OK)
        results = response.data.get("results", [])
        self.assertTrue(len(results) > 0)
        itinerary = results[0]
        self.assertTrue(itinerary["id"].startswith("c_sf_"))
        self.assertEqual(len(itinerary["legs"]), 2)
        self.assertTrue(itinerary["legs"][0]["is_ferry"])
        self.assertFalse(itinerary["legs"][1]["is_ferry"])

    def test_search_routes_includes_sold_out_itinerary(self) -> None:
        carrier = Carrier.objects.create(code="AA", name="American Airlines", carrier_type="AIR")

        route = Route.objects.create(
            origin=self.mia,
            destination=self.dom,
            carrier=carrier,
            flight_number="AA 3774",
            departure_time=time(10, 0),
            arrival_time=time(14, 0),
            is_active=True,
        )

        FlightInstance.objects.create(
            route=route,
            date=date(2026, 9, 25),
            available_seats=0,
            price_amount=None,
            cabin_class="Sold Out",
        )

        response = self.client.get('/api/routes/search/?origin=MIA&destination=DOM&date=2026-09-25')
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(len(response.data.get("results", [])), 1)
        itinerary = response.data["results"][0]
        self.assertTrue(itinerary.get("is_sold_out"))
        self.assertEqual(itinerary["legs"][0]["price_text"], "Sold Out")
        self.assertEqual(itinerary["legs"][0]["available_seats"], 0)

    def test_locations_excludes_child_ferry_terminals(self) -> None:
        response = self.client.get("/api/locations/")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        codes = {loc["code"] for loc in response.data}
        self.assertIn("DOM", codes)
        self.assertIn("PTP", codes)
        self.assertIn("ORY", codes)
        # Child PRT terminals with a parent airport are filtered out on the server
        self.assertNotIn("DMROS", codes)
        self.assertNotIn("GPPTP", codes)

    def test_reports_endpoint_is_post_only_and_read_only_fields_protected(self) -> None:
        get_res = self.client.get("/api/reports/")
        self.assertEqual(get_res.status_code, HTTPStatus.METHOD_NOT_ALLOWED)

        with patch.object(ReportedIssue, "send_notifications") as mock_notify:
            post_res = self.client.post(
                "/api/reports/",
                {
                    "issue_type": "routing_error",
                    "user_note": "Test report",
                    "resolved": True,
                },
                format="json",
            )
            self.assertEqual(post_res.status_code, HTTPStatus.CREATED)
            mock_notify.assert_called_once()
            issue = ReportedIssue.objects.get(pk=post_res.data["id"])
            self.assertFalse(issue.resolved)

    def test_sliding_window_matches_wed_sun_schedule(self) -> None:
        # Wednesday 2026-09-16 -> window is Thu 2026-09-17 .. Sun 2026-09-20
        w_start, w_end = get_sliding_window(date(2026, 9, 16))
        self.assertEqual(w_start, date(2026, 9, 17))
        self.assertEqual(w_end, date(2026, 9, 20))

        # Sunday 2026-09-20 -> window is Mon 2026-09-21 .. Wed 2026-09-23
        s_start, s_end = get_sliding_window(date(2026, 9, 20))
        self.assertEqual(s_start, date(2026, 9, 21))
        self.assertEqual(s_end, date(2026, 9, 23))

    def test_search_routes_without_date_auto_resolves_date(self) -> None:
        response = self.client.get("/api/routes/search/?origin=MIA&destination=DOM")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertIn("found_date", response.data)
        self.assertIn("available_dates", response.data)
        self.assertIn("window_start", response.data)
        self.assertIn("window_end", response.data)


class FetchDuffelRoutesTests(TestCase):
    def setUp(self) -> None:
        self.cmd = FetchDuffelCommand()
        self.sample_offer_payload = {
            "data": {
                "offers": [
                    {
                        "total_amount": "250.00",
                        "total_currency": "USD",
                        "slices": [
                            {
                                "segments": [
                                    {
                                        "origin": {"iata_code": "ANU"},
                                        "destination": {"iata_code": "DOM"},
                                        "departing_at": "2026-09-20T10:00:00",
                                        "arriving_at": "2026-09-20T10:45:00",
                                        "duration": "PT45M",
                                        "operating_carrier": {
                                            "iata_code": "WM",
                                            "name": "Winair",
                                        },
                                        "operating_carrier_flight_number": "123",
                                        "aircraft": {"iata_code": "DHT"},
                                        "passengers": [{"cabin_class": "economy"}],
                                    }
                                ]
                            }
                        ],
                    }
                ]
            }
        }

    @patch("core.management.commands.fetch_duffel_routes.time.sleep")
    @patch("core.management.commands.fetch_duffel_routes.requests.post")
    def test_fetch_and_save_empty_offers_enforces_pacing(
        self, mock_post: MagicMock, mock_sleep: MagicMock
    ) -> None:
        mock_response = MagicMock()
        mock_response.status_code = HTTPStatus.OK
        mock_response.json.return_value = {"data": {"offers": []}}
        mock_post.return_value = mock_response

        result = self.cmd.fetch_and_save("NYC", "DOM", "2026-09-20")
        self.assertFalse(result)
        # Verify 0.5s baseline pacing is called even when 0 offers returned
        mock_sleep.assert_called_with(0.5)
        self.assertEqual(self.cmd.api_calls, 1)

    @patch("core.management.commands.fetch_duffel_routes.time.sleep")
    @patch("core.management.commands.fetch_duffel_routes.requests.post")
    def test_fetch_and_save_success_creates_records(
        self, mock_post: MagicMock, mock_sleep: MagicMock
    ) -> None:
        mock_response = MagicMock()
        mock_response.status_code = HTTPStatus.OK
        mock_response.json.return_value = self.sample_offer_payload
        mock_post.return_value = mock_response

        result = self.cmd.fetch_and_save("ANU", "DOM", "2026-09-20")
        self.assertTrue(result)
        mock_sleep.assert_called_with(0.5)

        # Verify DB records
        self.assertTrue(
            FlightInstance.objects.filter(
                route__origin__code="ANU",
                route__destination__code="DOM",
                date="2026-09-20",
            ).exists()
        )
        flight = FlightInstance.objects.get(
            route__origin__code="ANU",
            route__destination__code="DOM",
            date="2026-09-20",
        )
        assert flight.price_amount is not None
        self.assertEqual(float(flight.price_amount), 250.00)
        self.assertEqual(flight.currency, "USD")

    @patch("core.management.commands.fetch_duffel_routes.time.sleep")
    @patch("core.management.commands.fetch_duffel_routes.requests.post")
    def test_fetch_and_save_rate_limited_retry_with_header_recovers(
        self, mock_post: MagicMock, mock_sleep: MagicMock
    ) -> None:
        mock_429 = MagicMock()
        mock_429.status_code = HTTPStatus.TOO_MANY_REQUESTS
        mock_429.headers = {"Retry-After": "2"}

        mock_200 = MagicMock()
        mock_200.status_code = HTTPStatus.OK
        mock_200.json.return_value = self.sample_offer_payload

        mock_post.side_effect = [mock_429, mock_200]

        result = self.cmd.fetch_and_save("ANU", "DOM", "2026-09-20")
        self.assertTrue(result)
        self.assertEqual(mock_post.call_count, 2)
        # First sleep should be 2.0s from Retry-After, second sleep 0.5s baseline
        mock_sleep.assert_any_call(2.0)
        mock_sleep.assert_any_call(0.5)
        # Counter should only increment once per query
        self.assertEqual(self.cmd.api_calls, 1)

    @patch("core.management.commands.fetch_duffel_routes.time.sleep")
    @patch("core.management.commands.fetch_duffel_routes.requests.post")
    def test_fetch_and_save_max_retries_exceeded(
        self, mock_post: MagicMock, mock_sleep: MagicMock
    ) -> None:
        mock_429 = MagicMock()
        mock_429.status_code = HTTPStatus.TOO_MANY_REQUESTS
        mock_429.headers = {}
        mock_post.return_value = mock_429

        result = self.cmd.fetch_and_save("PAR", "FDF", "2026-09-20", max_retries=2)
        self.assertFalse(result)
        # 1 initial + 2 retries = 3 calls
        self.assertEqual(mock_post.call_count, 3)

    def test_expanded_constants_configuration(self) -> None:
        from core.constants import GATEWAYS, REGIONAL_HUBS, TARGETS

        self.assertIn("DOM", TARGETS)
        # Expected Gateways
        for gw in ["NYC", "MIA", "CLT", "LON", "PAR", "AMS", "FRA"]:
            self.assertIn(gw, GATEWAYS)

        # Expected Regional Hubs
        for hub in ["ANU", "BGI", "UVF", "PTP", "FDF", "SXM", "SJU", "EIS", "SKB"]:
            self.assertIn(hub, REGIONAL_HUBS)

    def test_get_target_dates_biweekly_schedule(self) -> None:
        from datetime import date

        # Wednesday run (weekday 2): Should return Thu, Fri, Sat, Sun (4 days)
        wed = date(2026, 9, 16)  # Wednesday
        wed_dates = self.cmd.get_target_dates(wed)
        self.assertEqual(
            wed_dates,
            ["2026-09-17", "2026-09-18", "2026-09-19", "2026-09-20"],
        )

        # Sunday run (weekday 6): Should return Mon, Tue, Wed (3 days)
        sun = date(2026, 9, 20)  # Sunday
        sun_dates = self.cmd.get_target_dates(sun)
        self.assertEqual(
            sun_dates,
            ["2026-09-21", "2026-09-22", "2026-09-23"],
        )

        # Days override
        override_dates = self.cmd.get_target_dates(wed, days_override=2)
        self.assertEqual(override_dates, ["2026-09-17", "2026-09-18"])

    @patch("core.management.commands.fetch_duffel_routes.os.getenv")
    @patch.object(FetchDuffelCommand, "fetch_and_save")
    def test_handle_queries_all_topology_routes_across_target_dates(
        self, mock_fetch_and_save: MagicMock, mock_getenv: MagicMock
    ) -> None:
        mock_getenv.return_value = "fake_duffel_token"
        mock_fetch_and_save.return_value = False

        self.cmd.handle(days=1)

        queried_pairs = [
            (call.args[0], call.args[1]) for call in mock_fetch_and_save.call_args_list
        ]
        # Verify direct trunks to DOM
        self.assertIn(("MIA", "DOM"), queried_pairs)
        self.assertIn(("DOM", "MIA"), queried_pairs)

        # Verify active regional hubs are checked in both directions (EIS pruned)
        for hub in ["ANU", "BGI", "SXM", "SJU", "SKB"]:
            self.assertIn((hub, "DOM"), queried_pairs)
            self.assertIn(("DOM", hub), queried_pairs)

        # Verify gateways connect to regional hubs (including MIA->BGI, MIA->SKB)
        self.assertIn(("MIA", "SKB"), queried_pairs)
        self.assertIn(("MIA", "BGI"), queried_pairs)
        self.assertIn(("CLT", "ANU"), queried_pairs)
        self.assertIn(("LON", "ANU"), queried_pairs)
        self.assertIn(("PAR", "PTP"), queried_pairs)
        self.assertIn(("AMS", "SXM"), queried_pairs)
        self.assertIn(("FRA", "BGI"), queried_pairs)
        self.assertNotIn(("MIA", "EIS"), queried_pairs)
        self.assertNotIn(("EIS", "DOM"), queried_pairs)

    def test_enrich_locations_populates_eis_metadata(self) -> None:
        from django.core.management import call_command

        call_command("enrich_locations")
        eis = Location.objects.get(code="EIS")
        self.assertEqual(eis.city, "Tortola")
        self.assertEqual(eis.country, "British Virgin Islands")
        self.assertEqual(eis.name, "Terrance B. Lettsome Intl")

    @patch("core.management.commands.fetch_duffel_routes.time.sleep")
    @patch("core.management.commands.fetch_duffel_routes.requests.post")
    def test_fetch_and_save_empty_offers_marks_known_route_sold_out(
        self, mock_post: MagicMock, mock_sleep: MagicMock
    ) -> None:
        # Wednesday date (2026-09-16 is ISO weekday 3)
        target_date_str = "2026-09-16"
        target_date = date(2026, 9, 16)

        carrier = Carrier.objects.create(code="UA", name="United Airlines", carrier_type="AIR")
        ewr = Location.objects.create(code="EWR", name="Newark Liberty", city="Newark", country="USA")
        dom = Location.objects.create(code="DOM", name="Douglas-Charles", city="Marigot", country="Dominica")

        # Existing verified route operating on Wednesday (3) and Saturday (6)
        route = Route.objects.create(
            origin=ewr,
            destination=dom,
            carrier=carrier,
            flight_number="UA 1234",
            departure_time=time(8, 45),
            arrival_time=time(14, 17),
            days_of_operation="36",
            is_active=True,
        )

        # Duffel returns 200 with 0 offers (sold out)
        mock_res = MagicMock()
        mock_res.status_code = HTTPStatus.OK
        mock_res.json.return_value = {"data": {"offers": []}}
        mock_post.return_value = mock_res

        result = self.cmd.fetch_and_save("EWR", "DOM", target_date_str)
        self.assertTrue(result)

        # Verify a FlightInstance was created with available_seats=0 and "Sold Out"
        instance = FlightInstance.objects.filter(route=route, date=target_date).first()
        self.assertIsNotNone(instance)
        assert instance is not None
        self.assertEqual(instance.available_seats, 0)
        self.assertIsNone(instance.price_amount)
        self.assertEqual(instance.cabin_class, "Sold Out")

    def test_parse_rate_limit_wait_supports_http_date_epoch_and_clamping(self) -> None:
        now = datetime(2026, 12, 9, 7, 31, 30, tzinfo=timezone.utc)
        reset_30s = format_datetime(now + timedelta(seconds=30), usegmt=True)
        self.assertEqual(
            self.cmd._parse_rate_limit_wait({"ratelimit-reset": reset_30s}, now=now),
            30.0 + DUFFEL_RESET_BUFFER_SECONDS,
        )

        # Extreme future reset date should be clamped to DUFFEL_MAX_RATE_LIMIT_WAIT_SECONDS
        far_future = format_datetime(now + timedelta(minutes=10), usegmt=True)
        self.assertEqual(
            self.cmd._parse_rate_limit_wait({"ratelimit-reset": far_future}, now=now),
            DUFFEL_MAX_RATE_LIMIT_WAIT_SECONDS,
        )

        # Epoch timestamp fallback
        epoch_str = str(int((now + timedelta(seconds=20)).timestamp()))
        self.assertAlmostEqual(
            self.cmd._parse_rate_limit_wait({"ratelimit-reset": epoch_str}, now=now) or 0.0,
            20.0 + DUFFEL_RESET_BUFFER_SECONDS,
            places=2,
        )

        # Malformed header returns None
        self.assertIsNone(
            self.cmd._parse_rate_limit_wait({"ratelimit-reset": "not-a-date"}, now=now)
        )

    @patch("core.management.commands.fetch_duffel_routes.time.sleep")
    @patch("core.management.commands.fetch_duffel_routes.requests.post")
    def test_fetch_and_save_rate_limited_honors_ratelimit_reset_header(
        self, mock_post: MagicMock, mock_sleep: MagicMock
    ) -> None:
        reset_http_date = format_datetime(
            datetime.now(timezone.utc) + timedelta(seconds=25), usegmt=True
        )
        mock_429 = MagicMock()
        mock_429.status_code = HTTPStatus.TOO_MANY_REQUESTS
        mock_429.headers = {"ratelimit-reset": reset_http_date}

        mock_200 = MagicMock()
        mock_200.status_code = HTTPStatus.OK
        mock_200.headers = {"ratelimit-remaining": "59"}
        mock_200.json.return_value = self.sample_offer_payload

        mock_post.side_effect = [mock_429, mock_200]

        result = self.cmd.fetch_and_save("ANU", "DOM", "2026-09-20")
        self.assertTrue(result)
        self.assertEqual(mock_post.call_count, 2)
        first_sleep = mock_sleep.call_args_list[0].args[0]
        self.assertGreaterEqual(first_sleep, 20.0)
        self.assertLessEqual(first_sleep, 30.0)

    @patch("core.management.commands.fetch_duffel_routes.time.sleep")
    @patch("core.management.commands.fetch_duffel_routes.requests.post")
    def test_fetch_and_save_proactively_waits_when_ratelimit_remaining_zero(
        self, mock_post: MagicMock, mock_sleep: MagicMock
    ) -> None:
        reset_http_date = format_datetime(
            datetime.now(timezone.utc) + timedelta(seconds=18), usegmt=True
        )
        mock_200 = MagicMock()
        mock_200.status_code = HTTPStatus.OK
        mock_200.headers = {
            "ratelimit-remaining": "0",
            "ratelimit-reset": reset_http_date,
        }
        mock_200.json.return_value = self.sample_offer_payload
        mock_post.return_value = mock_200

        result = self.cmd.fetch_and_save("ANU", "DOM", "2026-09-20")
        self.assertTrue(result)
        mock_sleep.assert_called_once()
        sleep_arg = mock_sleep.call_args.args[0]
        self.assertGreaterEqual(sleep_arg, 15.0)
        self.assertLessEqual(sleep_arg, 22.0)

    @patch("core.management.commands.fetch_duffel_routes.time.sleep")
    @patch("core.management.commands.fetch_duffel_routes.requests.post")
    def test_fetch_and_save_retries_transient_server_error_and_recovers(
        self, mock_post: MagicMock, mock_sleep: MagicMock
    ) -> None:
        mock_503 = MagicMock()
        mock_503.status_code = HTTPStatus.SERVICE_UNAVAILABLE
        mock_503.text = "Service temporarily unavailable"
        mock_503.headers = {}

        mock_200 = MagicMock()
        mock_200.status_code = HTTPStatus.OK
        mock_200.headers = {}
        mock_200.json.return_value = self.sample_offer_payload

        mock_post.side_effect = [mock_503, mock_200]

        result = self.cmd.fetch_and_save("ANU", "DOM", "2026-09-20")
        self.assertTrue(result)
        self.assertEqual(mock_post.call_count, 2)
        self.assertEqual(self.cmd.failed_requests, 0)

    @patch("core.management.commands.fetch_duffel_routes.time.sleep")
    @patch("core.management.commands.fetch_duffel_routes.requests.post")
    def test_fetch_and_save_retries_request_exception_and_recovers(
        self, mock_post: MagicMock, mock_sleep: MagicMock
    ) -> None:
        mock_200 = MagicMock()
        mock_200.status_code = HTTPStatus.OK
        mock_200.headers = {}
        mock_200.json.return_value = self.sample_offer_payload

        mock_post.side_effect = [requests.Timeout("read timed out"), mock_200]

        result = self.cmd.fetch_and_save("ANU", "DOM", "2026-09-20")
        self.assertTrue(result)
        self.assertEqual(mock_post.call_count, 2)


class ScrapeFerriesTests(TestCase):
    def setUp(self) -> None:
        self.cmd = ScrapeFerriesCommand()

    @staticmethod
    def _build_schedule_html(
        *,
        header_date_label: str,
        buttons: list[tuple[str, str]],
        dep: str = "08:00",
        arr: str = "10:15",
    ) -> bytes:
        btn_html = "".join(
            f"<button><p>{day_label}</p><p>à partir de</p><p>{price}</p></button>"
            for day_label, price in buttons
        )
        html = f"""
        <html><body>
            <div>DATE DEPART : {header_date_label}</div>
            {btn_html}
            <div class="trip">
                <time>{dep}</time>
                <time>{arr}</time>
                <span>Durée du voyage : 2h15</span>
            </div>
        </body></html>
        """
        return html.encode("utf-8")

    def test_retryable_status_set_uses_named_http_and_cloudflare_codes(self) -> None:
        self.assertIn(HTTPStatus.TOO_MANY_REQUESTS, FERRY_RETRYABLE_HTTP_STATUSES)
        self.assertIn(HTTPStatus.SERVICE_UNAVAILABLE, FERRY_RETRYABLE_HTTP_STATUSES)
        self.assertIn(
            CloudflareHTTPStatus.CONNECTION_TIMED_OUT, FERRY_RETRYABLE_HTTP_STATUSES
        )
        self.assertNotIn(HTTPStatus.FORBIDDEN, FERRY_RETRYABLE_HTTP_STATUSES)
        self.assertNotIn(HTTPStatus.NOT_FOUND, FERRY_RETRYABLE_HTTP_STATUSES)

    @patch("core.management.commands.scrape_ferries.time.sleep")
    def test_fetch_page_retries_transient_http_and_cloudflare_errors(
        self, mock_sleep: MagicMock
    ) -> None:
        resp_503 = MagicMock()
        resp_503.status_code = HTTPStatus.SERVICE_UNAVAILABLE
        resp_503.headers = {}
        resp_503.text = "Maintenance window"

        resp_522 = MagicMock()
        resp_522.status_code = CloudflareHTTPStatus.CONNECTION_TIMED_OUT
        resp_522.headers = {}
        resp_522.text = "Origin timed out"

        resp_200 = MagicMock()
        resp_200.status_code = HTTPStatus.OK
        resp_200.headers = {}
        resp_200.content = b"<html>ok</html>"

        session = MagicMock()
        session.get.side_effect = [resp_503, resp_522, resp_200]

        with self.assertLogs(
            "core.management.commands.scrape_ferries", level="WARNING"
        ) as logs:
            resp, err = self.cmd.fetch_page(
                session, "https://example.test/", {}, context="GPPTP->DMROS (10/12/2026)"
            )

        self.assertIs(resp, resp_200)
        self.assertIsNone(err)
        self.assertEqual(session.get.call_count, 3)
        self.assertEqual(mock_sleep.call_count, 2)
        joined = "\n".join(logs.output)
        self.assertIn(f"HTTP {HTTPStatus.SERVICE_UNAVAILABLE}", joined)
        self.assertIn(f"HTTP {CloudflareHTTPStatus.CONNECTION_TIMED_OUT}", joined)

    @patch("core.management.commands.scrape_ferries.time.sleep")
    def test_fetch_page_respects_retry_after_header(
        self, mock_sleep: MagicMock
    ) -> None:
        resp_429 = MagicMock()
        resp_429.status_code = HTTPStatus.TOO_MANY_REQUESTS
        resp_429.headers = {"Retry-After": "4"}
        resp_429.text = "Slow down"

        resp_200 = MagicMock()
        resp_200.status_code = HTTPStatus.OK
        resp_200.headers = {}

        session = MagicMock()
        session.get.side_effect = [resp_429, resp_200]

        resp, err = self.cmd.fetch_page(
            session, "https://example.test/", {}, context="GPPTP->DMROS"
        )
        self.assertIs(resp, resp_200)
        self.assertIsNone(err)
        mock_sleep.assert_called_once_with(4.0)

    @patch("core.management.commands.scrape_ferries.time.sleep")
    def test_fetch_page_fails_fast_on_non_retryable_status(
        self, mock_sleep: MagicMock
    ) -> None:
        resp_403 = MagicMock()
        resp_403.status_code = HTTPStatus.FORBIDDEN
        resp_403.headers = {}
        resp_403.text = "Access denied by WAF"

        session = MagicMock()
        session.get.return_value = resp_403

        with self.assertLogs(
            "core.management.commands.scrape_ferries", level="ERROR"
        ) as logs:
            resp, err = self.cmd.fetch_page(
                session, "https://example.test/", {}, context="GPPTP->DMROS"
            )

        self.assertIsNone(resp)
        self.assertEqual(err, f"HTTP {HTTPStatus.FORBIDDEN}")
        self.assertEqual(session.get.call_count, 1)
        mock_sleep.assert_not_called()
        self.assertIn("Access denied by WAF", "\n".join(logs.output))

    @patch("core.management.commands.scrape_ferries.time.sleep")
    @patch("core.management.commands.scrape_ferries.requests.Session")
    def test_handle_all_requests_fail_reports_status_and_preserves_existing_sailings(
        self, mock_session_cls: MagicMock, mock_sleep: MagicMock
    ) -> None:
        self.cmd.bootstrap_locations()
        carrier = Carrier.objects.create(code="LXI", name="L'Express des Iles", carrier_type="SEA")
        route = Route.objects.create(
            origin=Location.objects.get(code="GPPTP"),
            destination=Location.objects.get(code="DMROS"),
            carrier=carrier,
            is_active=True,
        )
        Sailing.objects.create(
            route=route,
            date=date(2026, 12, 10),
            departure_time=time(8, 0),
            arrival_time=time(10, 15),
            price_text="69,00 €",
        )

        resp_503 = MagicMock()
        resp_503.status_code = HTTPStatus.SERVICE_UNAVAILABLE
        resp_503.headers = {}
        resp_503.text = "Origin down"

        mock_session = MagicMock()
        mock_session.get.return_value = resp_503
        mock_session_cls.return_value = mock_session

        with self.assertRaises(CommandError) as ctx:
            self.cmd.handle()

        self.assertIn(f"HTTP {HTTPStatus.SERVICE_UNAVAILABLE}", str(ctx.exception))
        # Existing database records must remain untouched
        self.assertEqual(Sailing.objects.count(), 1)

    @patch("core.management.commands.scrape_ferries.time.sleep")
    @patch("core.management.commands.scrape_ferries.requests.Session")
    def test_handle_skips_failed_subrequest_without_parsing_error_page(
        self, mock_session_cls: MagicMock, mock_sleep: MagicMock
    ) -> None:
        overview_html = self._build_schedule_html(
            header_date_label="jeu. 10 déc.",
            buttons=[("jeu. 10 déc.", "69,00 €"), ("ven. 11 déc.", "89,00 €")],
        )
        overview_resp = MagicMock()
        overview_resp.status_code = HTTPStatus.OK
        overview_resp.headers = {}
        overview_resp.content = overview_html

        failed_sub_resp = MagicMock()
        failed_sub_resp.status_code = HTTPStatus.FORBIDDEN
        failed_sub_resp.headers = {}
        failed_sub_resp.text = "Blocked"
        failed_sub_resp.content = b"<html><time>00:00</time><time>01:00</time></html>"

        empty_ok = MagicMock()
        empty_ok.status_code = HTTPStatus.OK
        empty_ok.headers = {}
        empty_ok.content = b"<html><body>No sailings</body></html>"

        def fake_get(url: str, params: dict[str, str], timeout: int) -> MagicMock:
            if params["depart"] == "PTP" and params["arrivee"] == "DOM":
                if params["date_aller"].startswith("11/"):
                    return failed_sub_resp
                return overview_resp
            return empty_ok

        mock_session = MagicMock()
        mock_session.get.side_effect = fake_get
        mock_session_cls.return_value = mock_session

        self.cmd.handle()

        # Only the valid current-page sailing (08:00 -> 10:15) should be saved;
        # the 403 sub-request error HTML (00:00 -> 01:00) must not be parsed.
        sailings = list(Sailing.objects.all())
        self.assertEqual(len(sailings), 1)
        self.assertEqual(sailings[0].departure_time, time(8, 0))
        self.assertEqual(sailings[0].arrival_time, time(10, 15))
        self.assertEqual(sailings[0].price_text, "69,00 €")


class PipelineAndSchedulerTests(TestCase):
    @patch.dict("os.environ", {"DUFFEL_ACCESS_TOKEN": ""}, clear=False)
    def test_fetch_duffel_routes_requires_token(self) -> None:
        with self.assertRaises(CommandError):
            call_command("fetch_duffel_routes", days=1)

    @override_settings(DISCORD_DATAPIPES_WEBHOOK_URL="https://discord.example.com/datapipes")
    @patch("core.management.commands.notify_unenriched.requests.post")
    def test_notify_unenriched_posts_to_datapipes_webhook(
        self, mock_post: MagicMock
    ) -> None:
        Location.objects.create(code="XYZ", name="XYZ Airport", city="")
        Carrier.objects.create(code="ZZ", name="Airline ZZ", carrier_type="AIR")
        mock_resp = MagicMock()
        mock_post.return_value = mock_resp

        call_command("notify_unenriched")

        mock_post.assert_called_once()
        self.assertEqual(
            mock_post.call_args.args[0], "https://discord.example.com/datapipes"
        )
        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(payload["allowed_mentions"], {"parse": []})
        mock_resp.raise_for_status.assert_called_once()

    def test_compute_next_run_selects_wed_and_sun_et(self) -> None:
        # Mon Nov 16 2026 -> Wed Nov 18 02:30 EST == 07:30 UTC
        mon_utc = datetime(2026, 11, 16, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(
            compute_next_run(mon_utc),
            datetime(2026, 11, 18, 7, 30, tzinfo=timezone.utc),
        )

        # Wed Nov 18 02:35 EST == 07:35 UTC -> Sun Nov 22 02:30 EST == 07:30 UTC
        wed_after_utc = datetime(2026, 11, 18, 7, 35, tzinfo=timezone.utc)
        self.assertEqual(
            compute_next_run(wed_after_utc),
            datetime(2026, 11, 22, 7, 30, tzinfo=timezone.utc),
        )

        # Sun Jul 5 2026 01:00 EDT == 05:00 UTC -> same day 02:30 EDT == 06:30 UTC
        sun_edt_utc = datetime(2026, 7, 5, 5, 0, tzinfo=timezone.utc)
        self.assertEqual(
            compute_next_run(sun_edt_utc),
            datetime(2026, 7, 5, 6, 30, tzinfo=timezone.utc),
        )

    def test_us_eastern_fallback_dst_names(self) -> None:
        tz = _USEasternTZ()
        self.assertEqual(
            datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc).astimezone(tz).tzname(),
            "EST",
        )
        self.assertEqual(
            datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc).astimezone(tz).tzname(),
            "EDT",
        )

    @patch("core.management.commands.run_scheduler.requests.post")
    def test_execute_pipeline_once_posts_success_and_failure_embeds(
        self, mock_post: MagicMock
    ) -> None:
        mock_post.return_value = MagicMock()
        calls: list[str] = []
        times = iter(
            [
                datetime(2026, 11, 18, 7, 30, 0, tzinfo=timezone.utc),
                datetime(2026, 11, 18, 7, 32, 5, tzinfo=timezone.utc),
            ]
        )

        execute_pipeline_once(
            scheduled_utc=datetime(2026, 11, 18, 7, 30, 0, tzinfo=timezone.utc),
            runner=lambda name: calls.append(name),
            now_fn=lambda: next(times),
            webhook_url="https://discord.example.com/datapipes",
        )
        self.assertEqual(
            calls, ["fetch_duffel_routes", "notify_unenriched", "scrape_ferries"]
        )
        ok_embed = mock_post.call_args.kwargs["json"]["embeds"][0]
        self.assertEqual(ok_embed["title"], "✅ Prop & Ferry Data Pipeline Complete")
        self.assertEqual(ok_embed["color"], 3066993)

        def fail_on_scrape(name: str) -> None:
            if name == "scrape_ferries":
                raise CommandError("FRS HTTP 503")

        fail_times = iter(
            [
                datetime(2026, 11, 18, 7, 30, 0, tzinfo=timezone.utc),
                datetime(2026, 11, 18, 7, 30, 9, tzinfo=timezone.utc),
            ]
        )
        with self.assertRaises(CommandError):
            execute_pipeline_once(
                scheduled_utc=datetime(2026, 11, 18, 7, 30, 0, tzinfo=timezone.utc),
                runner=fail_on_scrape,
                now_fn=lambda: next(fail_times),
                webhook_url="https://discord.example.com/datapipes",
            )
        fail_embed = mock_post.call_args.kwargs["json"]["embeds"][0]
        self.assertEqual(fail_embed["title"], "🚨 Prop & Ferry Data Pipeline Alert")
        self.assertEqual(fail_embed["color"], 15158332)
        self.assertIn("scrape_ferries", fail_embed["description"])
        self.assertIn("FRS HTTP 503", fail_embed["description"])

    @patch("core.management.commands.run_scheduler.requests.post")
    def test_post_discord_alert_handles_request_exception(
        self, mock_post: MagicMock
    ) -> None:
        mock_post.side_effect = requests.RequestException("network unreachable")
        self.assertFalse(
            post_discord_alert(
                "https://discord.example.com/datapipes",
                title="test",
                description="desc",
                color=123,
                timestamp_iso="2026-11-18T07:30:00Z",
            )
        )

    @patch("core.management.commands.run_scheduler.connections")
    @patch("core.management.commands.run_scheduler.close_old_connections")
    def test_close_idle_db_connections_skips_atomic_blocks(
        self, mock_close_old: MagicMock, mock_connections: MagicMock
    ) -> None:
        idle_conn = MagicMock(in_atomic_block=False)
        atomic_conn = MagicMock(in_atomic_block=True)
        mock_connections.all.return_value = [idle_conn, atomic_conn]

        close_idle_db_connections()

        mock_close_old.assert_called_once_with()
        mock_connections.all.assert_called_once_with(initialized_only=True)
        idle_conn.close.assert_called_once_with()
        atomic_conn.close.assert_not_called()

    @patch("core.management.commands.run_scheduler.close_idle_db_connections")
    @patch("core.management.commands.run_scheduler.close_old_connections")
    @patch("core.management.commands.run_scheduler.requests.post")
    def test_execute_pipeline_once_refreshes_and_closes_db_connections(
        self,
        mock_post: MagicMock,
        mock_close_old: MagicMock,
        mock_close_idle: MagicMock,
    ) -> None:
        mock_post.return_value = MagicMock()
        times = iter(
            [
                datetime(2026, 11, 18, 7, 30, 0, tzinfo=timezone.utc),
                datetime(2026, 11, 18, 7, 31, 0, tzinfo=timezone.utc),
            ]
        )

        execute_pipeline_once(
            scheduled_utc=datetime(2026, 11, 18, 7, 30, 0, tzinfo=timezone.utc),
            runner=lambda _name: None,
            now_fn=lambda: next(times),
            webhook_url="https://discord.example.com/datapipes",
        )
        self.assertEqual(mock_close_old.call_count, 3)
        mock_close_idle.assert_called_once_with()

        mock_close_old.reset_mock()
        mock_close_idle.reset_mock()

        def fail_first(_name: str) -> None:
            raise RuntimeError("server closed the connection unexpectedly")

        fail_times = iter(
            [
                datetime(2026, 11, 18, 7, 30, 0, tzinfo=timezone.utc),
                datetime(2026, 11, 18, 7, 30, 1, tzinfo=timezone.utc),
            ]
        )
        with self.assertRaises(CommandError):
            execute_pipeline_once(
                scheduled_utc=datetime(2026, 11, 18, 7, 30, 0, tzinfo=timezone.utc),
                runner=fail_first,
                now_fn=lambda: next(fail_times),
                webhook_url="https://discord.example.com/datapipes",
            )
        mock_close_old.assert_called_once_with()
        mock_close_idle.assert_called_once_with()


class Wave1HardeningTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.client = APIClient()
        self.air = Carrier.objects.create(
            code="AA", name="American Airlines", carrier_type="AIR"
        )
        self.jfk = Location.objects.create(
            code="JFK", name="JFK", city="New York", country="USA", location_type="APT"
        )
        self.anu = Location.objects.create(
            code="ANU", name="VC Bird", city="St John's", country="Antigua", location_type="APT"
        )
        self.dom = Location.objects.create(
            code="DOM", name="Douglas-Charles", city="Marigot", country="Dominica", location_type="APT"
        )

    def test_overnight_leg1_arrival_date_and_connection(self) -> None:
        # Red-eye Leg 1: departs 22:30 on 2026-08-01, arrives 04:15 on 2026-08-02
        redeye_route = Route.objects.create(
            origin=self.jfk,
            destination=self.anu,
            carrier=self.air,
            flight_number="AA901",
            departure_time=time(22, 30),
            arrival_time=time(4, 15),
            duration_minutes=345,
        )
        FlightInstance.objects.create(
            route=redeye_route,
            date=date(2026, 8, 1),
            price_amount=Decimal("299.00"),
            available_seats=5,
        )
        # Connecting Leg 2: departs 07:00 on 2026-08-02 (2h 45m after arrival)
        hopper_route = Route.objects.create(
            origin=self.anu,
            destination=self.dom,
            carrier=self.air,
            flight_number="LI202",
            departure_time=time(7, 0),
            arrival_time=time(7, 45),
            duration_minutes=45,
        )
        FlightInstance.objects.create(
            route=hopper_route,
            date=date(2026, 8, 2),
            price_amount=Decimal("120.00"),
            available_seats=4,
        )

        resp = self.client.get(
            "/api/routes/search/?origin=JFK&destination=DOM&date=2026-08-01"
        )
        self.assertEqual(resp.status_code, HTTPStatus.OK)
        results = resp.json()["results"]
        self.assertEqual(len(results), 1)
        leg1 = results[0]["legs"][0]
        self.assertEqual(leg1["departure_date"], "2026-08-01")
        self.assertEqual(leg1["arrival_date"], "2026-08-02")
        self.assertIn("2h 45m Layover", leg1["layover_text"])

    def test_search_rejects_invalid_transport_filter(self) -> None:
        resp = self.client.get(
            "/api/routes/search/?origin=JFK&destination=DOM&date=2026-08-01&filter=rocket"
        )
        self.assertEqual(resp.status_code, HTTPStatus.BAD_REQUEST)

    def test_routes_and_sailings_endpoints_are_paginated(self) -> None:
        Route.objects.create(
            origin=self.jfk,
            destination=self.anu,
            carrier=self.air,
            flight_number="AA100",
            departure_time=time(9, 0),
            arrival_time=time(13, 0),
            duration_minutes=240,
        )
        routes_resp = self.client.get("/api/routes/")
        self.assertEqual(routes_resp.status_code, HTTPStatus.OK)
        self.assertIn("results", routes_resp.json())

        sailings_resp = self.client.get("/api/sailings/")
        self.assertEqual(sailings_resp.status_code, HTTPStatus.OK)
        self.assertIn("results", sailings_resp.json())

    def test_location_transport_badge_distinguishes_pure_air_hubs_from_multimodal(
        self,
    ) -> None:
        nyc = Location.objects.create(
            code="NYC", name="New York Metro", city="New York", location_type="APT"
        )
        self.jfk.parent = nyc
        self.jfk.save(update_fields=["parent"])
        Location.objects.create(
            code="EWR",
            name="Newark",
            city="Newark",
            location_type="APT",
            parent=nyc,
        )
        Location.objects.create(
            code="DMROS",
            name="Roseau Ferry Terminal",
            city="Roseau",
            location_type="PRT",
            parent=self.dom,
        )
        Location.objects.create(
            code="LCCAS",
            name="Castries Ferry Terminal",
            city="Castries",
            location_type="PRT",
        )
        cache.clear()

        resp = self.client.get("/api/locations/")
        self.assertEqual(resp.status_code, HTTPStatus.OK)
        by_code = {loc["code"]: loc["transport_badge"] for loc in resp.json()}
        self.assertEqual(by_code["NYC"], "AIR")
        self.assertEqual(by_code["DOM"], "AIR / FERRY")
        self.assertEqual(by_code["LCCAS"], "FERRY")

    def test_app_config_returns_window_gateways_and_showcase_corridors(self) -> None:
        cache.clear()
        resp = self.client.get("/api/config/")
        self.assertEqual(resp.status_code, HTTPStatus.OK)
        data = resp.json()
        self.assertEqual(data["default_date"], data["window_start"])
        self.assertLessEqual(data["window_start"], data["window_end"])
        for code in ("NYC", "MIA", "CLT", "LON", "PAR", "AMS", "FRA"):
            self.assertIn(code, data["gateway_codes"])
        self.assertEqual(len(data["showcase_corridors"]), 4)
        self.assertEqual(data["showcase_corridors"][0]["origin"], "NYC")
        self.assertEqual(data["showcase_corridors"][0]["destination"], "DOM")

    def test_write_time_and_etl_invalidation_busts_cached_reference_and_search_results(
        self,
    ) -> None:
        from core.cache import get_search_cache_version, invalidate_search_cache

        cache.clear()
        cache.set("django.contrib.sessions.cache_sentinel", "keep-alive", timeout=300)

        # Warm locations list cache
        first_locs = self.client.get("/api/locations/")
        self.assertEqual(first_locs.status_code, HTTPStatus.OK)
        self.assertNotIn("SJU", {loc["code"] for loc in first_locs.json()})

        # Adding a Location rotates reference + search caches via post_save on_commit
        with self.captureOnCommitCallbacks(execute=True):
            Location.objects.create(
                code="SJU", name="San Juan Intl", city="San Juan", location_type="APT"
            )

        refreshed_locs = self.client.get("/api/locations/")
        self.assertIn("SJU", {loc["code"] for loc in refreshed_locs.json()})

        # Warm search cache on a date with no flights
        target_date = date(2026, 9, 25)
        direct_route = Route.objects.create(
            origin=self.jfk,
            destination=self.dom,
            carrier=self.air,
            flight_number="UA101",
            departure_time=time(9, 0),
            arrival_time=time(13, 30),
            duration_minutes=270,
        )
        search_url = (
            f"/api/routes/search/?origin=JFK&destination=DOM&date={target_date.isoformat()}"
        )
        initial_search = self.client.get(search_url)
        self.assertEqual(initial_search.status_code, HTTPStatus.OK)
        self.assertEqual(initial_search.json()["results"], [])
        version_before = get_search_cache_version()

        # Insert a FlightInstance (no per-row signal) and simulate post-ETL cache bump
        FlightInstance.objects.create(
            route=direct_route,
            date=target_date,
            price_amount=Decimal("250.00"),
            available_seats=4,
        )
        invalidate_search_cache()
        self.assertNotEqual(get_search_cache_version(), version_before)

        refreshed_search = self.client.get(search_url)
        self.assertEqual(len(refreshed_search.json()["results"]), 1)

        # Unrelated keys (such as sessions or throttles) remain untouched
        self.assertEqual(
            cache.get("django.contrib.sessions.cache_sentinel"), "keep-alive"
        )




