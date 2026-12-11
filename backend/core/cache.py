from __future__ import annotations

from uuid import uuid4

from django.core.cache import cache
from django.db import transaction

from .constants import (
    CACHE_KEY_CARRIERS,
    CACHE_KEY_LOCATIONS,
    CACHE_KEY_SEARCH_VERSION,
    CACHE_TOKEN_HEX_LENGTH,
    CACHE_TTL_VERSION,
)


def _new_token() -> str:
    return uuid4().hex[:CACHE_TOKEN_HEX_LENGTH]


def get_search_cache_version() -> str:
    """Return the active version token embedded in route search and available-date keys."""
    token = cache.get(CACHE_KEY_SEARCH_VERSION)
    if isinstance(token, str) and token:
        return token

    initial = _new_token()
    cache.add(CACHE_KEY_SEARCH_VERSION, initial, timeout=CACHE_TTL_VERSION)
    stored = cache.get(CACHE_KEY_SEARCH_VERSION)
    return stored if isinstance(stored, str) and stored else initial


def invalidate_search_cache() -> str:
    """Rotate the search/dates version token in O(1) without clearing sessions or throttles."""
    token = _new_token()
    cache.set(CACHE_KEY_SEARCH_VERSION, token, timeout=CACHE_TTL_VERSION)
    return token


def invalidate_reference_cache() -> str:
    """Invalidate cached location/carrier lists and rotate route search results."""
    cache.delete_many([CACHE_KEY_LOCATIONS, CACHE_KEY_CARRIERS])
    return invalidate_search_cache()


def schedule_reference_cache_invalidation() -> None:
    """Invalidate reference and search caches after the enclosing DB transaction commits."""
    transaction.on_commit(invalidate_reference_cache)
