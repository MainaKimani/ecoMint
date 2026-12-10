"""Saving regions and looking up which region a pin is in.

The rule that matters here: region boundaries never overlap, so every pin has at most
one region, one hub and one set of collection days. It is checked on every save, under
a lock, so two Admins saving overlapping regions at the same moment can't both succeed.
"""

import json

from django.contrib.gis.geos import Point
from django.db import connection, transaction

from apps.audit import services as audit
from config.api import ApiError

from .models import AreaInterest, Region

# Any fixed number works: it names the lock that serialises region saves.
_REGION_SAVE_LOCK = 7_420_001

# DE-9IM pattern "the interiors share at least one point". Unlike a plain
# intersects test, regions that only touch along a shared border pass, so Admins can
# draw neighbouring regions edge to edge.
_INTERIORS_OVERLAP = "T********"


def _describe(region: Region, fields) -> dict:
    """Audit values; the boundary as GeoJSON so the entry shows the drawn shape."""
    values = audit.field_values(region, fields)
    if "boundary" in values:
        values["boundary"] = json.loads(region.boundary.geojson)
    return values


def _check_no_overlap(boundary, exclude_pk=None) -> None:
    # Held until the transaction ends: the next save waits until this one is
    # committed and so sees its boundary.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_REGION_SAVE_LOCK])
    # Inactive regions count too: switching one back on must not create an overlap.
    clashes = Region.objects.filter(boundary__relate=(boundary, _INTERIORS_OVERLAP))
    if exclude_pk is not None:
        clashes = clashes.exclude(pk=exclude_pk)
    names = list(clashes.values_list("name", flat=True))
    if names:
        raise ApiError("region_overlap", f"This area overlaps {', '.join(sorted(names))}.", 409)


@transaction.atomic
def create(actor, request=None, **fields) -> Region:
    _check_no_overlap(fields["boundary"])
    return audit.create(
        Region, "region.created", actor=actor, request=request, describe=_describe, **fields
    )


@transaction.atomic
def update(region: Region, actor, request=None, **changes) -> Region:
    if "boundary" in changes:
        _check_no_overlap(changes["boundary"], exclude_pk=region.pk)
    return audit.update(
        region, changes, "region.updated", actor=actor, request=request, describe=_describe
    )


def lookup(point: Point) -> Region | None:
    """The region taking bookings at this pin, or None if there isn't one.

    Only regions that are on and whose hub is on: a hub receives trips only once an
    Admin activates it, so a region pointing at an inactive hub can't take bookings.
    A pin exactly on a shared border could fall in two regions; the first by name wins.
    """
    return (
        Region.objects.select_related("hub")
        .filter(active=True, hub__active=True, boundary__intersects=point)
        .first()
    )


def register_interest(point: Point, email: str, area_name: str = "", user=None) -> AreaInterest:
    """Records demand from outside every region. Not audited: it is a Minter's request,
    not a change to how EcoMint runs."""
    return AreaInterest.objects.create(
        location=point, email=email.strip().lower(), area_name=area_name, user=user
    )
