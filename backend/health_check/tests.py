from __future__ import annotations

from http import HTTPStatus
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse


class HealthCheckTests(TestCase):
    def test_health_check(self) -> None:
        url = reverse("health_simple")
        response = self.client.get(url)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(response.json(), {"status": "ok"})

    @patch("health_check.views.connection.cursor", side_effect=RuntimeError("db password leaked"))
    def test_health_detailed_hides_raw_exception(self, _mock_cursor: object) -> None:
        url = reverse("health_detailed")
        response = self.client.get(url)
        self.assertEqual(response.status_code, HTTPStatus.SERVICE_UNAVAILABLE)
        payload = response.json()
        self.assertEqual(payload["status"], "unhealthy")
        self.assertNotIn("db password leaked", str(payload))
