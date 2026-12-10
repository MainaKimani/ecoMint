"""Collection schedules and the collection days made from them.

Each region's weekly schedules are turned into concrete CollectionDay rows up to
DAYS_AHEAD days ahead; Minters book onto those rows. Two ways days are made:

- fill_days() adds any missing days and never removes one. The nightly job uses it,
  so a day's id stays stable from the moment the app first shows it.
- rebuild_days() runs when Admins change a schedule: it removes the region's open,
  schedule-made days that can still be booked, then fills again from the schedules
  as they are now.

Skipped days and Admin-added extra days are never removed by either, and a date that
already has a day (of any kind) is never given a second one.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from config.api import ApiError

from .models import WEEKDAY_ORDER, CollectionDay, CollectionSchedule, Region

DAYS_AHEAD = 8 * 7

# Windows and cutoffs are Nairobi wall-clock times.
LOCAL = ZoneInfo(settings.TIME_ZONE)


def cutoff_for(day: date, window_start, hours_before: int) -> datetime:
    """When booking closes for a day: hours_before the window opens, local time."""
    return datetime.combine(day, window_start, tzinfo=LOCAL) - timedelta(hours=hours_before)


def fill_days(region: Region, now: datetime | None = None) -> int:
    """Adds the region's missing schedule days up to DAYS_AHEAD. Returns how many."""
    now = now or timezone.now()
    today = timezone.localdate(now)
    schedules = list(region.schedules.filter(active=True))
    days = []
    for offset in range(DAYS_AHEAD + 1):
        day = today + timedelta(days=offset)
        for schedule in schedules:
            if WEEKDAY_ORDER.index(schedule.weekday) != day.weekday():
                continue
            cutoff = cutoff_for(day, schedule.window_start, schedule.cutoff_hours_before)
            if cutoff <= now:
                continue  # booking would already be closed: nobody could use it
            days.append(
                CollectionDay(
                    region=region,
                    date=day,
                    window_start=schedule.window_start,
                    window_end=schedule.window_end,
                    cutoff_at=cutoff,
                    source=CollectionDay.Source.SCHEDULE,
                )
            )
    # ignore_conflicts: dates that already have a day (skipped, extra, or made by an
    # earlier run) keep it. The unique (region, date) constraint makes this safe even
    # when the nightly job and an Admin's schedule change run at the same time.
    # With ignore_conflicts, bulk_create returns every row given, inserted or not, so
    # count the region's days before and after instead.
    existing = region.collection_days.count()
    CollectionDay.objects.bulk_create(days, ignore_conflicts=True)
    return region.collection_days.count() - existing


@transaction.atomic
def rebuild_days(region: Region, now: datetime | None = None) -> None:
    """Brings the region's bookable days in line with its schedules after a change."""
    now = now or timezone.now()
    # Lock the region so two schedule changes for it rebuild one after the other.
    Region.objects.select_for_update().filter(pk=region.pk).first()
    # Pickups don't exist yet. Once they do, days with bookings must be kept here so
    # a schedule change never moves or cancels a Minter's booked day.
    CollectionDay.objects.filter(
        region=region,
        source=CollectionDay.Source.SCHEDULE,
        status=CollectionDay.Status.OPEN,
        cutoff_at__gt=now,
    ).delete()
    fill_days(region, now)


def fill_all_regions() -> int:
    """The nightly top-up for every region with an active schedule, switched-off
    regions included so their days are ready the moment they are switched on."""
    regions = Region.objects.filter(schedules__active=True).distinct()
    return sum(fill_days(region) for region in regions)


@transaction.atomic
def create_schedule(region: Region, actor, request=None, **fields) -> CollectionSchedule:
    try:
        with transaction.atomic():
            schedule = audit.create(
                CollectionSchedule,
                "collection_schedule.created",
                actor=actor,
                request=request,
                region=region,
                **fields,
            )
    except IntegrityError:
        raise ApiError(
            "schedule_exists", "This region already has a schedule on that weekday.", 409
        ) from None
    rebuild_days(region)
    return schedule


@transaction.atomic
def update_schedule(schedule: CollectionSchedule, actor, request=None, **changes):
    try:
        with transaction.atomic():
            schedule = audit.update(
                schedule, changes, "collection_schedule.updated", actor=actor, request=request
            )
    except IntegrityError:
        raise ApiError(
            "schedule_exists", "This region already has a schedule on that weekday.", 409
        ) from None
    rebuild_days(schedule.region)
    return schedule


@transaction.atomic
def add_extra_day(region: Region, actor, request=None, **fields) -> CollectionDay:
    """A one-off collection day, e.g. an extra Saturday before Christmas."""
    try:
        with transaction.atomic():
            return audit.create(
                CollectionDay,
                "collection_day.added",
                actor=actor,
                request=request,
                region=region,
                source=CollectionDay.Source.EXTRA,
                **fields,
            )
    except IntegrityError:
        raise ApiError(
            "day_exists", "This region already has a collection day on that date.", 409
        ) from None


@transaction.atomic
def set_day_status(day: CollectionDay, status: str, actor, request=None) -> CollectionDay:
    """Skip a day (e.g. a public holiday) or open a skipped one again. Only while
    booking for it is still open: after the cutoff the day belongs to trips.

    Pickups don't exist yet; once they do, skipping a day must also move its pickups
    to the region's next collection day and tell the Minters."""
    if day.cutoff_at <= timezone.now():
        raise ApiError("day_past_cutoff", "Booking for this day has already closed.", 409)
    return audit.update(
        day, {"status": status}, "collection_day.status_changed", actor=actor, request=request
    )


def bookable_days(region: Region):
    """The days a Minter can book onto now, soonest first."""
    return region.collection_days.filter(
        status=CollectionDay.Status.OPEN, cutoff_at__gt=timezone.now()
    )
