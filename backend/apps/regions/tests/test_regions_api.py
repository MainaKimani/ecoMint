"""Regions: Admin set-up with the no-overlap rule, pin lookup and "notify me"."""

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AdminProfile, User
from apps.accounts.tests.conftest import access_token
from apps.audit.models import AuditLog
from apps.hubs.models import Hub
from apps.regions.models import AreaInterest, Region

pytestmark = pytest.mark.django_db

ADMIN = "/api/v1/admin/regions"


def square(west, south, size=0.02):
    """A GeoJSON square with its south-west corner at (west, south).

    Rounded because 36.78 + 0.02 is 36.800000000000004 in floating point: unrounded,
    "neighbouring" squares would really overlap by a hair, and the rule would be right
    to refuse them."""
    east, north = round(west + size, 6), round(south + size, 6)
    ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]
    return {"type": "Polygon", "coordinates": [ring]}


# Two squares side by side near Ruaka, sharing the 36.80 meridian as a border.
RUAKA = square(36.78, -1.22)
NEXT_DOOR = square(36.80, -1.22)
INSIDE_RUAKA = {"lat": -1.21, "lng": 36.79}


def client_for(user):
    client = APIClient()
    client.force_authenticate(user, token=access_token(user))
    client.user = user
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
def hub():
    return Hub.objects.create(
        name="Ruaka hub", address="Limuru Rd", location="POINT(36.79 -1.21)", active=True
    )


def create(ops, hub, boundary=RUAKA, name="Ruaka", **extra):
    return ops.post(
        ADMIN, {"name": name, "boundary": boundary, "hub": hub.pk, **extra}, format="json"
    )


def test_create_region_starts_off_and_is_audited(ops, hub):
    response = create(ops, hub)

    assert response.status_code == 201
    body = response.json()
    assert body["active"] is False
    # A drawn Polygon is stored and returned as a MultiPolygon.
    assert body["boundary"]["type"] == "MultiPolygon"
    assert body["boundary"]["coordinates"][0] == RUAKA["coordinates"]
    entry = AuditLog.objects.get(action="region.created")
    assert entry.after["boundary"]["type"] == "MultiPolygon"
    assert entry.after["hub"] == hub.pk


def test_overlapping_region_is_refused(ops, hub):
    create(ops, hub)

    response = create(ops, hub, boundary=square(36.79, -1.21), name="Overlap")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "region_overlap"
    assert "Ruaka" in response.json()["error"]["message"]


def test_regions_may_share_a_border(ops, hub):
    create(ops, hub)

    assert create(ops, hub, boundary=NEXT_DOOR, name="Next door").status_code == 201


def test_region_inside_another_counts_as_overlap(ops, hub):
    create(ops, hub)

    response = create(ops, hub, boundary=square(36.785, -1.215, size=0.005), name="Inner")

    assert response.status_code == 409


def test_inactive_regions_still_block_overlaps(ops, hub):
    create(ops, hub)  # starts switched off

    assert create(ops, hub, boundary=square(36.79, -1.21), name="Overlap").status_code == 409


def test_redraw_checks_overlaps_but_not_against_itself(ops, hub):
    ruaka = create(ops, hub).json()["id"]
    create(ops, hub, boundary=NEXT_DOOR, name="Next door")

    # Growing Ruaka a little within its own old area is fine...
    smaller = ops.patch(
        f"{ADMIN}/{ruaka}", {"boundary": square(36.781, -1.219, size=0.015)}, format="json"
    )
    assert smaller.status_code == 200
    # ...but not into its neighbour.
    wider = ops.patch(f"{ADMIN}/{ruaka}", {"boundary": square(36.78, -1.22, 0.03)}, format="json")
    assert wider.status_code == 409


def test_switch_on_is_audited(ops, hub):
    pk = create(ops, hub).json()["id"]

    ops.patch(f"{ADMIN}/{pk}", {"active": True}, format="json")

    entry = AuditLog.objects.get(action="region.updated")
    assert (entry.before, entry.after) == ({"active": False}, {"active": True})


@pytest.mark.parametrize(
    "boundary",
    [
        {"type": "Point", "coordinates": [36.79, -1.21]},
        {"type": "Polygon", "coordinates": "nope"},
        # A bow tie: the outline crosses itself.
        {
            "type": "Polygon",
            "coordinates": [
                [[36.78, -1.22], [36.80, -1.20], [36.80, -1.22], [36.78, -1.20], [36.78, -1.22]]
            ],
        },
    ],
)
def test_unusable_boundaries_are_refused(ops, hub, boundary):
    response = create(ops, hub, boundary=boundary)

    assert response.status_code == 400
    assert "boundary" in response.json()["error"]["fields"]


def lookup(client, pin):
    return client.get("/api/v1/regions/lookup", pin)


def test_lookup_finds_the_active_region_and_its_hub(ops, minter, hub):
    create(ops, hub, active=True)

    region = lookup(minter, INSIDE_RUAKA).json()["region"]

    assert region["name"] == "Ruaka"
    assert region["hub"] == {
        "id": hub.pk,
        "name": "Ruaka hub",
        "address": "Limuru Rd",
        "location": {"lat": -1.21, "lng": 36.79},
    }


@pytest.mark.parametrize(
    "region_active,hub_active,pin",
    [
        (True, True, {"lat": -1.03, "lng": 37.07}),  # Thika: outside every region
        (False, True, INSIDE_RUAKA),  # region switched off
        (True, False, INSIDE_RUAKA),  # its hub not yet active
    ],
)
def test_lookup_finds_nothing_where_no_region_takes_bookings(
    ops, minter, hub, region_active, hub_active, pin
):
    create(ops, hub, active=region_active)
    hub.active = hub_active
    hub.save()

    assert lookup(minter, pin).json() == {"region": None, "collection_days": []}


def test_lookup_needs_a_valid_pin(minter):
    response = lookup(minter, {"lat": 120, "lng": 36.79})

    assert response.status_code == 400
    assert "lat" in response.json()["error"]["fields"]


def test_notify_me_is_stored(minter):
    response = minter.post(
        "/api/v1/regions/interest",
        {
            "location": {"lat": -1.03, "lng": 37.07},
            "email": " Wanjiru@Example.com",
            "area_name": "Thika",
        },
        format="json",
    )

    assert response.status_code == 201
    interest = AreaInterest.objects.get()
    assert (interest.email, interest.area_name, interest.user) == (
        "wanjiru@example.com",
        "Thika",
        minter.user,
    )
    assert (interest.location.x, interest.location.y) == (37.07, -1.03)
    assert not Region.objects.exists()
