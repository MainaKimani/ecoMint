"""Collection schedules, the days made from them, and booking-day lookup.

Generation tests pass a fixed `now`, so they don't depend on today's date. API tests
use the real clock and pick a weekday a few days ahead, safely before any cutoff."""

from datetime import date, datetime, time, timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AdminProfile, User
from apps.accounts.tests.conftest import access_token
from apps.audit.models import AuditLog
from apps.hubs.models import Hub
from apps.regions import schedules
from apps.regions.models import WEEKDAY_ORDER, CollectionDay, CollectionSchedule, Region
from apps.regions.tasks import fill_collection_days

pytestmark = pytest.mark.django_db

LOCAL = schedules.LOCAL
RUAKA_BOUNDARY = "MULTIPOLYGON(((36.78 -1.22, 36.8 -1.22, 36.8 -1.2, 36.78 -1.2, 36.78 -1.22)))"
INSIDE_RUAKA = {"lat": -1.21, "lng": 36.79}


def local(*args) -> datetime:
    return datetime(*args, tzinfo=LOCAL)


def client_for(user):
    client = APIClient()
    client.force_authenticate(user, token=access_token(user))
    return client


@pytest.fixture
def ops():
    user = User.objects.create_user("ops@example.com", "pw", name="Ops", role="admin")
    AdminProfile.objects.create(user=user, admin_role="ops")
    return client_for(user)


@pytest.fixture
def minter():
    return client_for(User.objects.create_user("m@example.com", "pw", name="M", role="minter"))


@pytest.fixture
def ruaka():
    hub = Hub.objects.create(
        name="Ruaka hub", address="Limuru Rd", location="POINT(36.79 -1.21)", active=True
    )
    return Region.objects.create(name="Ruaka", boundary=RUAKA_BOUNDARY, hub=hub, active=True)


def wednesdays(region, **overrides):
    """Every Wednesday 9 am–5 pm, booking closes 15 h before: 6 pm on Tuesday."""
    fields = {
        "weekday": "wed",
        "window_start": time(9),
        "window_end": time(17),
        "cutoff_hours_before": 15,
        **overrides,
    }
    return CollectionSchedule.objects.create(region=region, **fields)


# --- generating days -------------------------------------------------------------

MONDAY_NOON = local(2026, 11, 30, 12)


def test_fill_makes_eight_weeks_of_days_with_the_cutoff(ruaka):
    wednesdays(ruaka)

    assert schedules.fill_days(ruaka, MONDAY_NOON) == 8

    days = list(ruaka.collection_days.all())
    assert [d.date for d in days][:2] == [date(2026, 12, 2), date(2026, 12, 9)]
    assert days[-1].date == date(2027, 1, 20)  # last Wednesday within 56 days
    assert days[0].cutoff_at == local(2026, 12, 1, 18)  # 6 pm the Tuesday before
    assert {(d.window_start, d.window_end, d.source) for d in days} == {
        (time(9), time(17), "schedule")
    }


def test_fill_leaves_out_a_day_whose_booking_already_closed(ruaka):
    wednesdays(ruaka)

    schedules.fill_days(ruaka, local(2026, 12, 1, 19))  # Tuesday 7 pm: too late

    assert ruaka.collection_days.first().date == date(2026, 12, 9)


def test_fill_only_adds_so_day_ids_stay_stable(ruaka):
    wednesdays(ruaka)
    schedules.fill_days(ruaka, MONDAY_NOON)
    ids = set(ruaka.collection_days.values_list("id", flat=True))

    # A week later one more Wednesday comes into range; the rest are untouched.
    assert schedules.fill_days(ruaka, MONDAY_NOON + timedelta(days=7)) == 1
    assert ids < set(ruaka.collection_days.values_list("id", flat=True))


def test_fill_keeps_a_skipped_day_skipped(ruaka):
    wednesdays(ruaka)
    schedules.fill_days(ruaka, MONDAY_NOON)
    ruaka.collection_days.filter(date=date(2026, 12, 9)).update(status="skipped")

    schedules.rebuild_days(ruaka, MONDAY_NOON)

    assert ruaka.collection_days.get(date=date(2026, 12, 9)).status == "skipped"
    assert ruaka.collection_days.count() == 8


def test_nightly_task_fills_every_region_with_a_schedule(ruaka):
    wednesdays(ruaka)

    assert fill_collection_days() > 0
    assert ruaka.collection_days.exists()


# --- schedules through the API ---------------------------------------------------


def weekday_in(days: int) -> tuple[str, date]:
    """The weekday name and date `days` from today."""
    day = timezone.localdate() + timedelta(days=days)
    return WEEKDAY_ORDER[day.weekday()], day


def add_schedule(ops, region, weekday, **overrides):
    body = {
        "weekday": weekday,
        "window_start": "09:00",
        "window_end": "17:00",
        "cutoff_hours_before": 15,
        **overrides,
    }
    return ops.post(f"/api/v1/admin/regions/{region.pk}/schedules", body, format="json")


def test_adding_a_schedule_makes_its_days_and_is_audited(ops, ruaka):
    weekday, first = weekday_in(3)

    response = add_schedule(ops, ruaka, weekday)

    assert response.status_code == 201
    assert ruaka.collection_days.first().date == first
    assert ruaka.collection_days.count() == 8
    assert AuditLog.objects.filter(action="collection_schedule.created").exists()


def test_one_schedule_per_weekday(ops, ruaka):
    weekday, _ = weekday_in(3)
    add_schedule(ops, ruaka, weekday)

    response = add_schedule(ops, ruaka, weekday)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "schedule_exists"


def test_changing_a_schedule_rebuilds_open_days_but_keeps_skipped_and_extra(ops, ruaka):
    weekday, first = weekday_in(3)
    schedule_id = add_schedule(ops, ruaka, weekday).json()["id"]
    skipped = ruaka.collection_days.get(date=first + timedelta(weeks=1))
    skipped.status = "skipped"
    skipped.save()
    extra = CollectionDay.objects.create(
        region=ruaka,
        date=first + timedelta(days=1),
        window_start=time(10),
        window_end=time(12),
        cutoff_at=timezone.now() + timedelta(days=2),
        source="extra",
    )

    response = ops.patch(
        f"/api/v1/admin/schedules/{schedule_id}", {"window_start": "08:00"}, format="json"
    )

    assert response.status_code == 200
    rebuilt = ruaka.collection_days.get(date=first)
    assert rebuilt.window_start == time(8)
    assert rebuilt.cutoff_at == datetime.combine(first, time(8), tzinfo=LOCAL) - timedelta(hours=15)
    assert ruaka.collection_days.get(pk=skipped.pk).status == "skipped"
    assert ruaka.collection_days.get(pk=extra.pk).window_start == time(10)


def test_switching_a_schedule_off_removes_its_open_days(ops, ruaka):
    weekday, _ = weekday_in(3)
    schedule_id = add_schedule(ops, ruaka, weekday).json()["id"]

    ops.patch(f"/api/v1/admin/schedules/{schedule_id}", {"active": False}, format="json")

    assert not ruaka.collection_days.exists()


@pytest.mark.parametrize(
    "overrides,field",
    [
        ({"weekday": "wed", "window_end": "08:00"}, "window_end"),
        ({"weekday": "wednesday"}, "weekday"),
        ({"weekday": "wed", "cutoff_hours_before": 24 * 8}, "cutoff_hours_before"),
    ],
)
def test_invalid_schedules_are_refused(ops, ruaka, overrides, field):
    response = add_schedule(ops, ruaka, **overrides)

    assert response.status_code == 400
    assert field in response.json()["error"]["fields"]


# --- extra and skipped days ------------------------------------------------------


def add_extra(ops, region, day, cutoff_at):
    body = {
        "date": day.isoformat(),
        "window_start": "09:00",
        "window_end": "13:00",
        "cutoff_at": cutoff_at.isoformat(),
    }
    return ops.post(f"/api/v1/admin/regions/{region.pk}/collection-days", body, format="json")


def test_add_an_extra_day(ops, ruaka):
    day = timezone.localdate() + timedelta(days=5)
    cutoff = datetime.combine(day, time(9), tzinfo=LOCAL) - timedelta(hours=15)

    response = add_extra(ops, ruaka, day, cutoff)

    assert response.status_code == 201
    assert response.json()["source"] == "extra"
    assert AuditLog.objects.filter(action="collection_day.added").exists()
    # The date is taken now.
    assert add_extra(ops, ruaka, day, cutoff).json()["error"]["code"] == "day_exists"


def test_extra_day_cutoff_must_be_before_the_window_and_in_the_future(ops, ruaka):
    day = timezone.localdate() + timedelta(days=5)
    after_start = datetime.combine(day, time(10), tzinfo=LOCAL)
    past = timezone.now() - timedelta(hours=1)

    assert add_extra(ops, ruaka, day, after_start).status_code == 400
    assert add_extra(ops, ruaka, day, past).status_code == 400


def test_skip_and_reopen_a_day(ops, minter, ruaka):
    weekday, first = weekday_in(3)
    add_schedule(ops, ruaka, weekday)
    day = ruaka.collection_days.get(date=first)

    skipped = ops.patch(
        f"/api/v1/admin/collection-days/{day.pk}", {"status": "skipped"}, format="json"
    )
    assert skipped.json()["status"] == "skipped"
    offered = [d["date"] for d in lookup(minter)["collection_days"]]
    assert first.isoformat() not in offered

    ops.patch(f"/api/v1/admin/collection-days/{day.pk}", {"status": "open"}, format="json")
    assert lookup(minter)["collection_days"][0]["date"] == first.isoformat()
    assert AuditLog.objects.filter(action="collection_day.status_changed").count() == 2


def test_days_past_their_cutoff_cannot_be_skipped(ops, ruaka):
    day = CollectionDay.objects.create(
        region=ruaka,
        date=timezone.localdate(),
        window_start=time(9),
        window_end=time(17),
        cutoff_at=timezone.now() - timedelta(hours=1),
        source="schedule",
    )

    response = ops.patch(
        f"/api/v1/admin/collection-days/{day.pk}", {"status": "skipped"}, format="json"
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "day_past_cutoff"


# --- lookup ----------------------------------------------------------------------


def lookup(client):
    return client.get("/api/v1/regions/lookup", INSIDE_RUAKA).json()


def test_lookup_offers_bookable_days_soonest_first(ops, minter, ruaka):
    weekday, first = weekday_in(3)
    add_schedule(ops, ruaka, weekday)
    # A day whose booking has closed is not offered.
    CollectionDay.objects.create(
        region=ruaka,
        date=timezone.localdate(),
        window_start=time(9),
        window_end=time(17),
        cutoff_at=timezone.now() - timedelta(minutes=1),
        source="extra",
    )

    days = lookup(minter)["collection_days"]

    assert days[0]["date"] == first.isoformat()
    assert days[0]["window_start"] == "09:00:00"
    assert len(days) == 8
    assert [d["date"] for d in days] == sorted(d["date"] for d in days)


def test_lookup_outside_every_region_offers_no_days(minter):
    body = minter.get("/api/v1/regions/lookup", {"lat": -1.03, "lng": 37.07}).json()

    assert body == {"region": None, "collection_days": []}
