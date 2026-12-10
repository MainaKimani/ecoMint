"""Assigning riders to regions, with at most one primary rider per region."""

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AdminProfile, User
from apps.accounts.tests.conftest import access_token, make_rider
from apps.audit.models import AuditLog
from apps.hubs.models import Hub
from apps.regions.models import Region, RegionRider

pytestmark = pytest.mark.django_db

BOUNDARY = "MULTIPOLYGON(((36.78 -1.22, 36.8 -1.22, 36.8 -1.2, 36.78 -1.2, 36.78 -1.22)))"


@pytest.fixture
def ops():
    user = User.objects.create_user("ops@example.com", "pw", name="Kevin", role="admin")
    AdminProfile.objects.create(user=user, admin_role="ops")
    client = APIClient()
    client.force_authenticate(user, token=access_token(user))
    return client


@pytest.fixture
def ruaka():
    hub = Hub.objects.create(name="Hub", address="A", location="POINT(36.79 -1.21)")
    return Region.objects.create(name="Ruaka", boundary=BOUNDARY, hub=hub)


def riders_url(region, rider=None):
    return f"/api/v1/admin/regions/{region.pk}/riders" + (f"/{rider.pk}" if rider else "")


def assign(ops, region, rider, primary=False):
    return ops.post(riders_url(region), {"rider": rider.pk, "is_primary": primary}, format="json")


def test_assign_riders_primary_first(ops, ruaka):
    otieno, wanjiku = make_rider("otieno@example.com"), make_rider("wanjiku@example.com")

    assert assign(ops, ruaka, otieno).status_code == 201
    assign(ops, ruaka, wanjiku, primary=True)

    listed = ops.get(riders_url(ruaka)).json()
    assert [(r["rider_name"], r["is_primary"]) for r in listed] == [
        ("Wanjiku", True),
        ("Otieno", False),
    ]
    assert AuditLog.objects.filter(action="region_rider.assigned").count() == 2


def test_a_new_primary_replaces_the_old_one(ops, ruaka):
    otieno, wanjiku = make_rider("otieno@example.com"), make_rider("wanjiku@example.com")
    assign(ops, ruaka, otieno, primary=True)

    assign(ops, ruaka, wanjiku, primary=True)

    assert list(RegionRider.objects.filter(is_primary=True).values_list("rider", flat=True)) == [
        wanjiku.pk
    ]
    # And by switching an existing assignment.
    ops.patch(riders_url(ruaka, otieno), {"is_primary": True}, format="json")
    assert RegionRider.objects.get(is_primary=True).rider == otieno


def test_a_rider_may_cover_several_regions(ops, ruaka):
    hub = ruaka.hub
    kasarani = Region.objects.create(
        name="Kasarani",
        boundary="MULTIPOLYGON(((36.9 -1.22, 36.92 -1.22, 36.92 -1.2, 36.9 -1.2, 36.9 -1.22)))",
        hub=hub,
    )
    otieno = make_rider("otieno@example.com")

    assign(ops, ruaka, otieno, primary=True)

    assert assign(ops, kasarani, otieno, primary=True).status_code == 201


def test_only_approved_riders_once_per_region(ops, ruaka):
    pending = make_rider("new@example.com", approved=False)
    otieno = make_rider("otieno@example.com")
    assign(ops, ruaka, otieno)

    assert assign(ops, ruaka, pending).json()["error"]["code"] == "rider_not_approved"
    assert assign(ops, ruaka, otieno).json()["error"]["code"] == "already_assigned"
    minter = User.objects.create_user("m@example.com", "pw", name="M", role="minter")
    assert assign(ops, ruaka, minter).json()["error"]["code"] == "rider_not_approved"


def test_unassign(ops, ruaka):
    otieno = make_rider("otieno@example.com")
    assign(ops, ruaka, otieno, primary=True)

    assert ops.delete(riders_url(ruaka, otieno)).status_code == 204
    assert not RegionRider.objects.exists()
    assert AuditLog.objects.filter(action="region_rider.unassigned").exists()
    assert ops.delete(riders_url(ruaka, otieno)).status_code == 404
