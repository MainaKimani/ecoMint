"""Issuing and returning kit. Every change is audited, which is the item's history:
who had it, from when, until when."""

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from config.api import ApiError

from .holders import describe_holder
from .models import KitItem


def _locked(item: KitItem) -> KitItem:
    # Lock only the item's row: Postgres can't lock the empty side of a nullable join.
    return (
        KitItem.objects.select_for_update(of=("self",))
        .select_related("rider", "hub")
        .get(pk=item.pk)
    )


@transaction.atomic
def register(admin, request=None, **fields) -> KitItem:
    try:
        with transaction.atomic():
            return audit.create(
                KitItem, "kit_item.registered", actor=admin, request=request, **fields
            )
    except IntegrityError:
        raise ApiError("serial_exists", "This serial number is already registered.", 409) from None


@transaction.atomic
def update(item: KitItem, admin, request=None, **changes) -> KitItem:
    """Edit serial/notes, or move between in stock, in repair and retired. Issuing and
    returning have their own steps, so the holder and dates stay consistent."""
    item = _locked(item)
    if "status" in changes and item.status == KitItem.Status.ISSUED:
        raise ApiError("item_issued", "Return the item before changing its status.", 409)
    try:
        with transaction.atomic():
            return audit.update(item, changes, "kit_item.updated", actor=admin, request=request)
    except IntegrityError:
        raise ApiError("serial_exists", "This serial number is already registered.", 409) from None


@transaction.atomic
def issue(item: KitItem, rider, hub, admin, request=None) -> KitItem:
    item = _locked(item)
    if item.status != KitItem.Status.IN_STOCK:
        raise ApiError("not_in_stock", "Only items in stock can be issued.", 409)
    item.status, item.rider, item.hub = KitItem.Status.ISSUED, rider, hub
    item.issued_at = timezone.now()
    item.save(update_fields=["status", "rider", "hub", "issued_at"])
    audit.record(
        "kit_item.issued",
        item,
        actor=admin,
        request=request,
        after={"to": describe_holder(rider, hub)},
    )
    return item


@transaction.atomic
def return_item(item: KitItem, admin, request=None, *, to_repair: bool = False) -> KitItem:
    """Back to EcoMint: into stock, or straight to repair if it came back damaged."""
    item = _locked(item)
    if item.status != KitItem.Status.ISSUED:
        raise ApiError("not_issued", "This item isn't issued to anyone.", 409)
    holder = describe_holder(item.rider, item.hub)
    item.status = KitItem.Status.IN_REPAIR if to_repair else KitItem.Status.IN_STOCK
    item.rider = item.hub = None
    item.returned_at = timezone.now()
    item.save(update_fields=["status", "rider", "hub", "returned_at"])
    audit.record(
        "kit_item.returned",
        item,
        actor=admin,
        request=request,
        after={"from": holder, "status": item.status},
    )
    return item
