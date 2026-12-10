"""Price lists: draft → published → retired. Only a draft can change; publishing it
retires the live list in the same transaction. Every step is audited."""

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from apps.audit import services as audit
from config.api import ApiError

from .models import BulkRate, PriceEntry, PriceList

SETTINGS = ("hub_weight_tolerance_pct", "min_pickup_value_kes")


def live() -> PriceList | None:
    return PriceList.objects.filter(status=PriceList.Status.PUBLISHED).first()


def _sheet(price_list: PriceList) -> dict:
    """The prices of a list as plain values, for audit entries."""
    return {
        "entries": list(
            price_list.entries.values("device_model", "category", "condition", "amount_kes")
        ),
        "bulk_rates": list(price_list.bulk_rates.values("category", "kes_per_kg")),
    }


def _draft_for_update(price_list: PriceList) -> PriceList:
    price_list = PriceList.objects.select_for_update().get(pk=price_list.pk)
    if price_list.status != PriceList.Status.DRAFT:
        raise ApiError("price_list_not_draft", "Only a draft price list can be changed.", 409)
    return price_list


@transaction.atomic
def create_draft(actor, request=None) -> PriceList:
    """A new draft, starting as a copy of the live list so Admins change only what
    differs."""
    source = live()
    version = (PriceList.objects.aggregate(v=Max("version"))["v"] or 0) + 1
    try:
        with transaction.atomic():  # one draft at a time is a database constraint
            draft = PriceList.objects.create(
                version=version, **({f: getattr(source, f) for f in SETTINGS} if source else {})
            )
    except IntegrityError:
        raise ApiError("draft_exists", "Publish or discard the current draft first.", 409) from None
    if source:
        PriceEntry.objects.bulk_create(
            PriceEntry(
                price_list=draft,
                device_model_id=e.device_model_id,
                category_id=e.category_id,
                condition_id=e.condition_id,
                amount_kes=e.amount_kes,
            )
            for e in source.entries.all()
        )
        BulkRate.objects.bulk_create(
            BulkRate(price_list=draft, category_id=r.category_id, kes_per_kg=r.kes_per_kg)
            for r in source.bulk_rates.all()
        )
    audit.record(
        "price_list.draft_created",
        draft,
        actor=actor,
        request=request,
        after={"version": version, "copied_from": source.version if source else None},
    )
    return draft


@transaction.atomic
def update_settings(price_list: PriceList, actor, request=None, **changes) -> PriceList:
    _draft_for_update(price_list)
    return audit.update(price_list, changes, "price_list.updated", actor=actor, request=request)


@transaction.atomic
def replace_prices(price_list: PriceList, entries, bulk_rates, actor, request=None):
    """Replaces the draft's whole price sheet with the one given."""
    price_list = _draft_for_update(price_list)
    before = _sheet(price_list)
    price_list.entries.all().delete()
    price_list.bulk_rates.all().delete()
    PriceEntry.objects.bulk_create(PriceEntry(price_list=price_list, **e) for e in entries)
    BulkRate.objects.bulk_create(BulkRate(price_list=price_list, **r) for r in bulk_rates)
    audit.record(
        "price_list.prices_replaced",
        price_list,
        actor=actor,
        request=request,
        before=before,
        after=_sheet(price_list),
    )
    return price_list


@transaction.atomic
def publish(price_list: PriceList, actor, request=None) -> PriceList:
    price_list = _draft_for_update(price_list)
    previous = PriceList.objects.select_for_update().filter(status=PriceList.Status.PUBLISHED)
    previous = previous.first()
    if previous:
        previous.status = PriceList.Status.RETIRED
        previous.save(update_fields=["status"])
    price_list.status = PriceList.Status.PUBLISHED
    price_list.published_at = timezone.now()
    price_list.save(update_fields=["status", "published_at"])
    audit.record(
        "price_list.published",
        price_list,
        actor=actor,
        request=request,
        after={
            "version": price_list.version,
            "retired": previous.version if previous else None,
            **audit.field_values(price_list, SETTINGS),
            **_sheet(price_list),
        },
    )
    return price_list


@transaction.atomic
def discard(price_list: PriceList, actor, request=None) -> None:
    price_list = _draft_for_update(price_list)
    audit.record(
        "price_list.discarded",
        price_list,
        actor=actor,
        request=request,
        before={"version": price_list.version, **_sheet(price_list)},
    )
    price_list.delete()
