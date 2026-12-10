"""Rider rate agreements: consecutive, never backdated, never edited once used."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AdminProfile, User
from apps.accounts.tests.conftest import access_token, make_rider
from apps.audit.models import AuditLog
from apps.trips import rates
from apps.trips.models import RiderRateAgreement
from apps.uploads import services as uploads

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate


@pytest.fixture(autouse=True)
def documents_uploaded(monkeypatch):
    monkeypatch.setattr(uploads.storage, "exists", lambda key: True)


@pytest.fixture
def ops():
    user = User.objects.create_user("ops@example.com", "pw", name="Kevin", role="admin")
    AdminProfile.objects.create(user=user, admin_role="ops")
    client = APIClient()
    client.force_authenticate(user, token=access_token(user))
    client.user = user
    return client


@pytest.fixture
def rider():
    return make_rider("otieno@example.com")


def record(ops, rider, starts, **overrides):
    body = {
        "base_kes": "200",
        "per_km_kes": "25.50",
        "per_pickup_kes": "30",
        "effective_from": starts.isoformat(),
        "signed_document_key": f"rate-agreements/{ops.user.pk}/signed.jpg",
        **overrides,
    }
    return ops.post(f"/api/v1/admin/riders/{rider.pk}/rate-agreements", body, format="json")


def test_record_first_agreement(ops, rider):
    response = record(ops, rider, TODAY())

    assert response.status_code == 201
    body = response.json()
    assert (body["per_km_kes"], body["effective_to"]) == ("25.50", None)
    assert "X-Amz-Expires=300" in body["signed_document_url"]
    assert AuditLog.objects.filter(action="rate_agreement.created").exists()


def test_new_agreement_ends_the_current_one_the_day_before(ops, rider):
    first = record(ops, rider, TODAY()).json()["id"]
    monday = TODAY() + timedelta(days=7)

    record(ops, rider, monday, per_km_kes="30")

    assert RiderRateAgreement.objects.get(pk=first).effective_to == monday - timedelta(days=1)
    listed = ops.get(f"/api/v1/admin/riders/{rider.pk}/rate-agreements").json()
    assert [a["per_km_kes"] for a in listed] == ["30.00", "25.50"]  # newest first


def test_in_force_picks_the_agreement_for_each_date(ops, rider):
    record(ops, rider, TODAY())
    record(ops, rider, TODAY() + timedelta(days=7), per_km_kes="30")

    assert rates.in_force(rider, TODAY() + timedelta(days=6)).per_km_kes == Decimal("25.50")
    assert rates.in_force(rider, TODAY() + timedelta(days=7)).per_km_kes == Decimal("30")
    assert rates.in_force(rider, TODAY() - timedelta(days=1)) is None


def test_agreements_cannot_be_backdated_or_start_before_the_latest(ops, rider):
    backdated = record(ops, rider, TODAY() - timedelta(days=1))
    record(ops, rider, TODAY() + timedelta(days=7))
    before_latest = record(ops, rider, TODAY() + timedelta(days=3))

    assert backdated.json()["error"]["code"] == "backdated"
    assert before_latest.status_code == 409
    assert before_latest.json()["error"]["code"] == "starts_too_early"


def test_only_approved_riders_get_agreements(ops):
    pending = make_rider("new@example.com", approved=False)

    response = record(ops, pending, TODAY())

    assert response.json()["error"]["code"] == "rider_not_approved"


def test_document_must_be_the_admins_own_upload(ops, rider):
    response = record(ops, rider, TODAY(), signed_document_key="rate-agreements/999/x.jpg")

    assert response.status_code == 400
    assert "signed_document_key" in response.json()["error"]["fields"]


@pytest.mark.parametrize("field", ["base_kes", "per_km_kes", "per_pickup_kes"])
def test_rates_cannot_be_negative(ops, rider, field):
    assert record(ops, rider, TODAY(), **{field: "-1"}).status_code == 400


def test_delete_an_unused_agreement_reopens_the_previous_one(ops, rider):
    first = record(ops, rider, TODAY()).json()["id"]
    mistake = record(ops, rider, TODAY() + timedelta(days=7)).json()["id"]

    response = ops.delete(f"/api/v1/admin/rate-agreements/{mistake}")

    assert response.status_code == 204
    assert RiderRateAgreement.objects.get(pk=first).effective_to is None
    assert AuditLog.objects.filter(action="rate_agreement.deleted").exists()


def test_cannot_delete_an_older_or_already_used_agreement(ops, rider):
    used = RiderRateAgreement.objects.create(
        rider=rider,
        base_kes=0,
        per_km_kes=20,
        per_pickup_kes=20,
        effective_from=TODAY() - timedelta(days=30),
        signed_document_key="k",
        created_by=ops.user,
    )
    assert ops.delete(f"/api/v1/admin/rate-agreements/{used.pk}").json()["error"]["code"] == (
        "in_use"
    )

    record(ops, rider, TODAY() + timedelta(days=7))
    older = ops.delete(f"/api/v1/admin/rate-agreements/{used.pk}")
    assert older.json()["error"]["code"] == "not_latest"
