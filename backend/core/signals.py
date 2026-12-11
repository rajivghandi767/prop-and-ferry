from __future__ import annotations

from typing import Any

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .cache import schedule_reference_cache_invalidation
from .models import Carrier, Location, Route


@receiver(post_save, sender=Location, dispatch_uid="core_location_save_invalidate")
@receiver(post_delete, sender=Location, dispatch_uid="core_location_delete_invalidate")
@receiver(post_save, sender=Carrier, dispatch_uid="core_carrier_save_invalidate")
@receiver(post_delete, sender=Carrier, dispatch_uid="core_carrier_delete_invalidate")
@receiver(post_save, sender=Route, dispatch_uid="core_route_save_invalidate")
@receiver(post_delete, sender=Route, dispatch_uid="core_route_delete_invalidate")
def invalidate_core_caches(**kwargs: Any) -> None:
    schedule_reference_cache_invalidation()
