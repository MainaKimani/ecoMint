"""Assigning riders to regions.

Only approved riders are assigned. Each region has at most one primary rider: making
someone primary takes it from whoever had it, in the same transaction (the database
also refuses two primaries, should two Admins do it at once).
"""

from django.db import IntegrityError, transaction

from apps.accounts.models import RiderProfile, User
from apps.audit import services as audit
from config.api import ApiError

from .models import Region, RegionRider


def _approved_rider(rider_id: int) -> User:
    rider = User.objects.filter(
        pk=rider_id, role=User.Role.RIDER, rider_profile__status=RiderProfile.Status.APPROVED
    ).first()
    if rider is None:
        raise ApiError("rider_not_approved", "Only approved riders can be assigned.", 409)
    return rider


def _take_primary(region: Region, keep: RegionRider | None = None) -> None:
    """Clears the region's current primary (other than `keep`)."""
    current = region.rider_links.select_for_update().filter(is_primary=True)
    if keep is not None:
        current = current.exclude(pk=keep.pk)
    current.update(is_primary=False)


def _save(link: RegionRider, **kwargs) -> None:
    try:
        with transaction.atomic():
            link.save(**kwargs)
    except IntegrityError:
        raise ApiError(
            "assignment_changed", "Someone changed this region's riders; try again.", 409
        ) from None


@transaction.atomic
def assign(region: Region, rider_id: int, is_primary: bool, admin, request=None) -> RegionRider:
    rider = _approved_rider(rider_id)
    if RegionRider.objects.filter(region=region, rider=rider).exists():
        raise ApiError("already_assigned", "This rider is already in this region.", 409)
    if is_primary:
        _take_primary(region)
    link = RegionRider(region=region, rider=rider, is_primary=is_primary)
    _save(link)
    audit.record(
        "region_rider.assigned",
        link,
        actor=admin,
        request=request,
        after={"region": region.pk, "rider": rider.pk, "is_primary": is_primary},
    )
    return link


@transaction.atomic
def set_primary(link: RegionRider, is_primary: bool, admin, request=None) -> RegionRider:
    link = RegionRider.objects.select_for_update().get(pk=link.pk)
    if link.is_primary == is_primary:
        return link
    if is_primary:
        _take_primary(link.region, keep=link)
    link.is_primary = is_primary
    _save(link, update_fields=["is_primary"])
    audit.record(
        "region_rider.primary_changed",
        link,
        actor=admin,
        request=request,
        after={"region": link.region_id, "rider": link.rider_id, "is_primary": is_primary},
    )
    return link


@transaction.atomic
def unassign(link: RegionRider, admin, request=None) -> None:
    """Removes a rider from a region. Trips don't exist yet; once they do, the
    rider's upcoming trips there must be reassigned first."""
    audit.record(
        "region_rider.unassigned",
        link,
        actor=admin,
        request=request,
        before={"region": link.region_id, "rider": link.rider_id, "is_primary": link.is_primary},
    )
    link.delete()
