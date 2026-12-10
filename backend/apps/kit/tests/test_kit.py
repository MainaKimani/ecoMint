"""The kit register: register, issue, return, repair and retire."""

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AdminProfile, User
from apps.accounts.tests.conftest import access_token, make_rider
from apps.audit.models import AuditLog
from apps.hubs.models import Hub
from apps.kit.models import KitItem

pytestmark = pytest.mark.django_db


@pytest.fixture
def ops():
    user = User.objects.create_user("ops@example.com", "pw", name="Kevin", role="admin")
    AdminProfile.objects.create(user=user, admin_role="ops")
    client = APIClient()
    client.force_authenticate(user, token=access_token(user))
    return client


@pytest.fixture
def scale(ops):
    return ops.post(
        "/api/v1/admin/kit", {"kind": "scale", "serial": "SC-001"}, format="json"
    ).json()


def test_register_starts_in_stock_and_serials_are_unique(ops, scale):
    assert (scale["status"], scale["holder"]) == ("in_stock", None)
    again = ops.post("/api/v1/admin/kit", {"kind": "scale", "serial": "SC-001"}, format="json")
    # Caught by the serializer's uniqueness check; the service's 409 covers a race.
    assert again.status_code == 400
    # The same serial on a different kind of device is a different item.
    other = ops.post("/api/v1/admin/kit", {"kind": "scanner", "serial": "SC-001"}, format="json")
    assert other.status_code == 201


def test_issue_to_a_rider_and_return_to_repair(ops, scale):
    otieno = make_rider("otieno@example.com")

    issued = ops.post(f"/api/v1/admin/kit/{scale['id']}/issue", {"rider": otieno.pk}, format="json")
    assert issued.json()["holder"] == {"kind": "rider", "id": otieno.pk, "name": "Otieno"}
    assert [i["serial"] for i in ops.get("/api/v1/admin/kit", {"rider": otieno.pk}).json()] == [
        "SC-001"
    ]

    returned = ops.post(
        f"/api/v1/admin/kit/{scale['id']}/return", {"to_repair": True}, format="json"
    ).json()
    assert (returned["status"], returned["holder"]) == ("in_repair", None)
    assert returned["returned_at"]
    actions = list(AuditLog.objects.values_list("action", flat=True).order_by("id"))
    assert actions[-2:] == ["kit_item.issued", "kit_item.returned"]


def test_issue_to_a_hub(ops, scale):
    hub = Hub.objects.create(name="Ruaka hub", address="A", location="POINT(36.79 -1.21)")

    issued = ops.post(f"/api/v1/admin/kit/{scale['id']}/issue", {"hub": hub.pk}, format="json")

    assert issued.json()["holder"]["kind"] == "hub"


def test_issue_needs_one_approved_holder_and_stock(ops, scale):
    pending = make_rider("new@example.com", approved=False)
    hub = Hub.objects.create(name="Hub", address="A", location="POINT(36.79 -1.21)")
    url = f"/api/v1/admin/kit/{scale['id']}/issue"

    assert ops.post(url, {"rider": pending.pk}, format="json").status_code == 400
    assert ops.post(url, {}, format="json").status_code == 400
    both = {"rider": make_rider("o@example.com").pk, "hub": hub.pk}
    assert ops.post(url, both, format="json").status_code == 400

    ops.post(url, {"hub": hub.pk}, format="json")
    assert ops.post(url, {"hub": hub.pk}, format="json").json()["error"]["code"] == "not_in_stock"


def test_status_changes_only_while_not_issued(ops, scale):
    url = f"/api/v1/admin/kit/{scale['id']}"
    assert ops.patch(url, {"status": "retired"}, format="json").json()["status"] == "retired"
    assert ops.patch(url, {"status": "issued"}, format="json").status_code == 400

    ops.patch(url, {"status": "in_stock"}, format="json")
    hub = Hub.objects.create(name="Hub", address="A", location="POINT(36.79 -1.21)")
    ops.post(f"{url}/issue", {"hub": hub.pk}, format="json")
    assert ops.patch(url, {"status": "in_repair"}, format="json").json()["error"]["code"] == (
        "item_issued"
    )
    # Notes can still be edited while issued.
    assert ops.patch(url, {"notes": "Calibrated"}, format="json").status_code == 200


def test_holder_filter_must_be_a_number(ops):
    response = ops.get("/api/v1/admin/kit", {"rider": "otieno"})

    assert response.status_code == 400


def test_database_refuses_an_issued_item_without_a_holder():
    from django.db import IntegrityError

    with pytest.raises(IntegrityError):
        KitItem.objects.create(kind="scale", serial="X", status="issued")
