"""Recording riders' rate agreements.

The rule: a rider's agreements cover consecutive date ranges with no overlap, and no
agreement already in use is changed. So:

- a new agreement starts today or later, after the latest one's start; the latest is
  ended the day before it (rates change "from Monday", never backdated);
- the latest agreement can be deleted while it hasn't been used yet (it starts today
  or later), which reopens the one before it. That is how a mistake is corrected.

Changes for one rider are serialised by locking the rider's account row.
"""

from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import RiderProfile, User
from apps.audit import services as audit
from config.api import ApiError

from .models import RiderRateAgreement

RATE_FIELDS = ("base_kes", "per_km_kes", "per_pickup_kes", "effective_from")


def _lock_approved_rider(rider_id: int) -> User:
    rider = User.objects.select_for_update().filter(pk=rider_id, role=User.Role.RIDER).first()
    if rider is None:
        raise ApiError("not_found", "Rider not found.", 404)
    approved = RiderProfile.objects.filter(user=rider, status=RiderProfile.Status.APPROVED).exists()
    if not approved:
        raise ApiError("rider_not_approved", "Rates are agreed with approved riders.", 409)
    return rider


def _latest(rider: User) -> RiderRateAgreement | None:
    return rider.rate_agreements.order_by("-effective_from").first()


@transaction.atomic
def record(rider_id: int, admin: User, request=None, **fields) -> RiderRateAgreement:
    """Records a new agreement and ends the current one the day before it starts."""
    rider = _lock_approved_rider(rider_id)
    starts = fields["effective_from"]
    if starts < timezone.localdate():
        raise ApiError("backdated", "An agreement can't start in the past.", 400)
    latest = _latest(rider)
    if latest is not None and starts <= latest.effective_from:
        raise ApiError(
            "starts_too_early",
            f"It must start after {latest.effective_from:%d %b %Y}, when the latest "
            "agreement starts. Delete that one first to replace it.",
            409,
        )
    if latest is not None:
        latest.effective_to = starts - timedelta(days=1)
        latest.save(update_fields=["effective_to"])
    agreement = RiderRateAgreement.objects.create(rider=rider, created_by=admin, **fields)
    audit.record(
        "rate_agreement.created",
        agreement,
        actor=admin,
        request=request,
        after={
            **audit.field_values(agreement, RATE_FIELDS),
            "rider": rider.pk,
            "ends_previous": latest.pk if latest else None,
        },
    )
    return agreement


@transaction.atomic
def delete(agreement: RiderRateAgreement, admin: User, request=None) -> None:
    """Deletes a not-yet-used agreement (the latest, starting today or later) and
    reopens the one before it.

    Trips don't exist yet. Once they do, an agreement a trip was paid on must also be
    refused here, even if it started today."""
    rider = User.objects.select_for_update().get(pk=agreement.rider_id)
    latest = _latest(rider)
    if latest is None or latest.pk != agreement.pk:
        raise ApiError("not_latest", "Only the latest agreement can be deleted.", 409)
    if agreement.effective_from < timezone.localdate():
        raise ApiError("in_use", "This agreement is already in force for past days.", 409)
    audit.record(
        "rate_agreement.deleted",
        agreement,
        actor=admin,
        request=request,
        before={**audit.field_values(agreement, RATE_FIELDS), "rider": rider.pk},
    )
    agreement.delete()
    previous = _latest(rider)
    if previous is not None:
        previous.effective_to = None
        previous.save(update_fields=["effective_to"])


def in_force(rider: User, on: date) -> RiderRateAgreement | None:
    """The agreement a trip on this date is paid with, if any."""
    return (
        rider.rate_agreements.filter(effective_from__lte=on)
        .exclude(effective_to__lt=on)
        .order_by("-effective_from")
        .first()
    )
