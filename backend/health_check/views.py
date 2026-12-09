from __future__ import annotations

from http import HTTPStatus
import logging
import os
import time
from typing import Any

from django.conf import settings
from django.db import connection
from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

logger = logging.getLogger(__name__)


@csrf_exempt
@require_http_methods(["GET"])
def health_detailed(request: HttpRequest) -> JsonResponse:
    """
    Comprehensive health check for internal production monitoring.
    """
    health_data: dict[str, Any] = {
        "status": "healthy",
        "timestamp": time.time(),
        "service": "prop-ferry-backend",
        "checks": {},
    }

    overall_status = HTTPStatus.OK

    # Database check
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        health_data["checks"]["database"] = {"status": "healthy"}
    except Exception:
        logger.exception("Detailed health check failed on database probe.")
        health_data["checks"]["database"] = {
            "status": "unhealthy",
            "error": "Database connectivity check failed.",
        }
        overall_status = HTTPStatus.SERVICE_UNAVAILABLE

    # Static files check
    try:
        static_root = getattr(settings, "STATIC_ROOT", None)
        if static_root and os.path.exists(static_root):
            health_data["checks"]["static_files"] = {"status": "healthy"}
        else:
            health_data["checks"]["static_files"] = {
                "status": "warning",
                "message": "static files not found",
            }
    except Exception:
        logger.exception("Detailed health check failed on static files probe.")
        health_data["checks"]["static_files"] = {
            "status": "unhealthy",
            "error": "Static files check failed.",
        }

    if overall_status != HTTPStatus.OK:
        health_data["status"] = "unhealthy"

    return JsonResponse(health_data, status=overall_status)


@csrf_exempt
@require_http_methods(["GET"])
def health_simple(request: HttpRequest) -> JsonResponse:
    """
    Simple health check for load balancers.
    """
    return JsonResponse({"status": "ok"}, status=HTTPStatus.OK)
