import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AdminProfile, User
from apps.accounts.tests.conftest import access_token
from apps.audit.models import AuditLog
from apps.hubs.models import Hub

pytestmark = pytest.mark.django_db

RUAKA = {
    "name": "Ruaka",
    "address": "Limuru Road, Ruaka",
    "location": {"lat": -1.2056, "lng": 36.7869},
    "opening_hours": {"mon": {"open": "08:00", "close": "17:00"}},
    "capacity": 400,
}


@pytest.fixture
def ops():
    user = User.objects.create_user("ops@example.com", "pw", name="Ops", role="admin")
    AdminProfile.objects.create(user=user, admin_role="ops")
    client = APIClient()
    client.force_authenticate(user, token=access_token(user))
    client.user = user
    return client


def create(client, **overrides):
    return client.post("/api/v1/admin/hubs", {**RUAKA, **overrides}, format="json")


def test_create_hub_starts_inactive_and_is_audited(ops):
    response = create(ops)

    assert response.status_code == 201
    body = response.json()
    assert body["active"] is False
    assert body["location"] == {"lat": -1.2056, "lng": 36.7869}
    assert body["opening_hours"] == {"mon": {"open": "08:00", "close": "17:00"}}

    hub = Hub.objects.get(pk=body["id"])
    assert (hub.location.x, hub.location.y) == (36.7869, -1.2056)
    entry = AuditLog.objects.get(action="hub.created")
    assert entry.actor == ops.user
    assert entry.object_id == str(hub.pk)
    assert entry.after["location"] == {"lat": -1.2056, "lng": 36.7869}


def test_list_and_get(ops):
    create(ops, name="Westlands")
    hub_id = create(ops).json()["id"]

    names = [h["name"] for h in ops.get("/api/v1/admin/hubs").json()]
    assert names == ["Ruaka", "Westlands"]
    assert ops.get(f"/api/v1/admin/hubs/{hub_id}").json()["name"] == "Ruaka"
    assert ops.get("/api/v1/admin/hubs/999").status_code == 404


def test_activate_audits_only_the_change(ops):
    hub_id = create(ops).json()["id"]

    response = ops.patch(f"/api/v1/admin/hubs/{hub_id}", {"active": True}, format="json")

    assert response.status_code == 200
    assert response.json()["active"] is True
    entry = AuditLog.objects.get(action="hub.updated")
    assert (entry.before, entry.after) == ({"active": False}, {"active": True})


def test_patch_without_changes_writes_no_audit_entry(ops):
    hub_id = create(ops).json()["id"]

    ops.patch(f"/api/v1/admin/hubs/{hub_id}", {"capacity": 400}, format="json")

    assert not AuditLog.objects.filter(action="hub.updated").exists()


def test_move_hub(ops):
    hub_id = create(ops).json()["id"]

    ops.patch(
        f"/api/v1/admin/hubs/{hub_id}", {"location": {"lat": -1.26, "lng": 36.8}}, format="json"
    )

    hub = Hub.objects.get(pk=hub_id)
    assert (hub.location.x, hub.location.y) == (36.8, -1.26)


@pytest.mark.parametrize(
    "overrides,field",
    [
        ({"name": "Ruaka"}, "name"),  # taken by the first hub
        ({"location": {"lat": 95, "lng": 36.8}}, "location"),
        ({"location": "Ruaka"}, "location"),
        ({"opening_hours": {"mon": {"open": "17:00", "close": "08:00"}}}, "opening_hours"),
        ({"opening_hours": {"monday": {"open": "08:00", "close": "17:00"}}}, "opening_hours"),
        ({"opening_hours": {"mon": {"open": "8am", "close": "17:00"}}}, "opening_hours"),
        ({"capacity": -1}, "capacity"),
    ],
)
def test_invalid_hubs_are_refused(ops, overrides, field):
    create(ops)

    response = create(ops, **overrides)

    assert response.status_code == 400
    assert field in response.json()["error"]["fields"]
