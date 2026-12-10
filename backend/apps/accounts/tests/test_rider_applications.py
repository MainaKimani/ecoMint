"""Becoming a rider: sign-up, the application, and the Admin's review.

Storage isn't needed: "was the document uploaded" is answered by a stand-in, and
download links are signed locally."""

import hashlib

import pytest
from django.db import connection
from rest_framework.test import APIClient

from apps.accounts.models import AdminProfile, RiderProfile, User
from apps.audit.models import AuditLog
from apps.uploads import services as uploads
from config.encryption import blind_index

from .conftest import access_token

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def documents_uploaded(monkeypatch):
    monkeypatch.setattr(uploads.storage, "exists", lambda key: True)


def client_for(user):
    client = APIClient()
    client.force_authenticate(user, token=access_token(user))
    client.user = user
    return client


@pytest.fixture
def applicant():
    user = User.objects.create_user(
        "otieno@example.com",
        "pw",
        name="Otieno",
        phone="+254712345678",
        role="rider",
        status="pending_approval",
    )
    return client_for(user)


@pytest.fixture
def ops():
    user = User.objects.create_user("ops@example.com", "pw", name="Kevin", role="admin")
    AdminProfile.objects.create(user=user, admin_role="ops")
    return client_for(user)


def application(user, **overrides):
    docs = f"rider-documents/{user.pk}"
    return {
        "home_area": "Ruaka",
        "mpesa_phone": "+254712345678",
        "national_id_number": "12345678",
        "licence_number": "dl1234567",
        "kra_pin": "a123456789z",
        "bike_make_model": "Boxer 150",
        "bike_plate": "kmdx123y",
        "bike_colour_year": "Red, 2021",
        "bike_insured_with_carrier": True,
        "next_of_kin_name": "Akinyi",
        "next_of_kin_relationship": "Sister",
        "next_of_kin_phone": "+254722000000",
        "id_front_key": f"{docs}/front.jpg",
        "id_back_key": f"{docs}/back.jpg",
        "licence_key": f"{docs}/licence.jpg",
        "selfie_key": f"{docs}/selfie.jpg",
        "declaration": True,
        **overrides,
    }


def submit(client, **overrides):
    return client.put(
        "/api/v1/rider/application", application(client.user, **overrides), format="json"
    )


# --- sign-up ---------------------------------------------------------------------


def test_sign_up_creates_a_pending_rider_and_signs_in():
    response = APIClient().post(
        "/api/v1/auth/rider-sign-up",
        {
            "email": "Otieno@Example.com",
            "password": "a-long-enough-passphrase",
            "name": "Otieno",
            "phone": "+254712345678",
        },
        format="json",
    )

    assert response.status_code == 201
    assert {"access", "refresh"} <= set(response.json())
    user = User.objects.get(email="otieno@example.com")
    assert (user.role, user.status) == ("rider", "pending_approval")
    # The new session reaches the application screen but nothing else.
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.json()['access']}")
    assert client.get("/api/v1/rider/application").status_code == 404  # none yet
    assert client.get("/api/v1/catalogue").status_code == 403


def test_sign_up_refuses_a_taken_email_and_a_weak_password(applicant):
    base = {"name": "X", "phone": "+254712345678"}
    taken = APIClient().post(
        "/api/v1/auth/rider-sign-up",
        {**base, "email": "otieno@example.com", "password": "a-long-enough-passphrase"},
        format="json",
    )
    weak = APIClient().post(
        "/api/v1/auth/rider-sign-up",
        {**base, "email": "new@example.com", "password": "123"},
        format="json",
    )

    assert taken.status_code == 409
    assert taken.json()["error"]["code"] == "email_taken"
    assert weak.status_code == 400
    assert "password" in weak.json()["error"]["fields"]


# --- the application -------------------------------------------------------------


def test_submit_application(applicant):
    response = submit(applicant)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "submitted"
    assert body["bike_plate"] == "KMDX 123Y"  # stored one way
    # Secret numbers never come back to the phone.
    assert "national_id_number" not in body
    profile = RiderProfile.objects.get(pk=applicant.user.pk)
    assert (profile.licence_number, profile.kra_pin) == ("DL1234567", "A123456789Z")
    entry = AuditLog.objects.get(action="rider_application.submitted")
    assert "national_id_number" not in entry.after


def test_id_numbers_are_encrypted_in_the_database(applicant):
    submit(applicant)

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT national_id_number, licence_number FROM accounts_riderprofile WHERE user_id=%s",
            [applicant.user.pk],
        )
        stored_id, stored_licence = cursor.fetchone()
    assert "12345678" not in stored_id
    assert "DL1234567" not in stored_licence
    assert RiderProfile.objects.get(pk=applicant.user.pk).national_id_number == "12345678"


@pytest.mark.parametrize(
    "overrides,field",
    [
        ({"national_id_number": "12-34"}, "national_id_number"),
        ({"kra_pin": "123"}, "kra_pin"),
        ({"bike_plate": "KCA 123A"}, "bike_plate"),  # a car plate
        ({"mpesa_phone": "0712345678"}, "mpesa_phone"),
        ({"declaration": False}, "declaration"),
        ({"selfie_key": "rider-documents/999/selfie.jpg"}, "selfie_key"),  # someone else's
    ],
)
def test_invalid_applications_are_refused(applicant, overrides, field):
    response = submit(applicant, **overrides)

    assert response.status_code == 400
    assert field in response.json()["error"]["fields"]
    assert not RiderProfile.objects.exists()


def test_documents_must_really_be_uploaded(applicant, monkeypatch):
    monkeypatch.setattr(uploads.storage, "exists", lambda key: False)

    response = submit(applicant)

    assert response.status_code == 400
    assert "id_front_key" in response.json()["error"]["fields"]


def test_kra_pin_is_optional(applicant):
    assert submit(applicant, kra_pin="").status_code == 200


def test_no_changes_while_under_review(applicant):
    submit(applicant)

    response = submit(applicant, home_area="Kasarani")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "application_under_review"


# --- review ----------------------------------------------------------------------


def test_queue_lists_submitted_applications(ops, applicant):
    submit(applicant)

    queue = ops.get("/api/v1/admin/rider-applications", {"status": "submitted"}).json()

    assert [(a["id"], a["name"], a["status"]) for a in queue] == [
        (applicant.user.pk, "Otieno", "submitted")
    ]
    assert ops.get("/api/v1/admin/rider-applications", {"status": "approved"}).json() == []


def test_admin_sees_numbers_and_document_links_and_the_view_is_audited(ops, applicant):
    submit(applicant)

    body = ops.get(f"/api/v1/admin/rider-applications/{applicant.user.pk}").json()

    assert body["national_id_number"] == "12345678"
    assert set(body["documents"]) == {"id_front", "id_back", "licence", "selfie"}
    assert "X-Amz-Expires=300" in body["documents"]["selfie"]
    assert AuditLog.objects.filter(action="rider_application.viewed", actor=ops.user).exists()


def test_approve_activates_the_rider(ops, applicant):
    submit(applicant)

    response = ops.post(f"/api/v1/admin/rider-applications/{applicant.user.pk}/approve")

    assert response.status_code == 200
    applicant.user.refresh_from_db()
    assert applicant.user.status == "active"
    profile = RiderProfile.objects.get(pk=applicant.user.pk)
    assert (profile.status, profile.reviewed_by) == ("approved", ops.user)
    assert AuditLog.objects.filter(action="rider_application.approved").exists()
    # Approved riders can't rewrite their application.
    assert submit(applicant).json()["error"]["code"] == "already_approved"


def test_reject_then_resubmit(ops, applicant):
    submit(applicant)

    rejected = ops.post(
        f"/api/v1/admin/rider-applications/{applicant.user.pk}/reject",
        {"reason": "The licence photo is blurred."},
        format="json",
    )
    assert rejected.status_code == 200
    own = applicant.get("/api/v1/rider/application").json()
    assert (own["status"], own["rejection_reason"]) == (
        "rejected",
        "The licence photo is blurred.",
    )
    applicant.user.refresh_from_db()
    assert applicant.user.status == "pending_approval"

    again = submit(applicant)

    assert again.json()["status"] == "submitted"
    assert again.json()["rejection_reason"] == ""
    assert AuditLog.objects.filter(action="rider_application.resubmitted").exists()


def test_only_submitted_applications_can_be_decided(ops, applicant):
    submit(applicant)
    ops.post(f"/api/v1/admin/rider-applications/{applicant.user.pk}/approve")

    again = ops.post(f"/api/v1/admin/rider-applications/{applicant.user.pk}/approve")
    reject = ops.post(
        f"/api/v1/admin/rider-applications/{applicant.user.pk}/reject",
        {"reason": "x"},
        format="json",
    )

    assert again.json()["error"]["code"] == "not_under_review"
    assert reject.status_code == 409


# --- one rider account per national ID ------------------------------------------


@pytest.fixture
def second_applicant():
    user = User.objects.create_user(
        "twin@example.com", "pw", name="Twin", role="rider", status="pending_approval"
    )
    return client_for(user)


def test_a_national_id_can_be_used_by_one_rider_account_only(applicant, second_applicant):
    submit(applicant)

    response = submit(second_applicant)  # same ID number, another account

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "national_id_in_use"
    # Nothing says which account holds it.
    assert "otieno" not in response.json()["error"]["message"].lower()
    assert not RiderProfile.objects.filter(pk=second_applicant.user.pk).exists()


def test_resubmitting_keeps_your_own_id_number(ops, applicant):
    submit(applicant)
    ops.post(
        f"/api/v1/admin/rider-applications/{applicant.user.pk}/reject",
        {"reason": "Blurred photo."},
        format="json",
    )

    assert submit(applicant).status_code == 200


def test_id_number_is_stored_only_as_a_keyed_hash_besides_the_ciphertext(applicant, settings):
    submit(applicant)
    profile = RiderProfile.objects.get(pk=applicant.user.pk)

    assert profile.national_id_hash == blind_index("12345678")
    # A plain hash would let anyone try all 8-digit numbers; the key prevents that.
    assert profile.national_id_hash != hashlib.sha256(b"12345678").hexdigest()


def test_admin_finds_a_rider_by_national_id(ops, applicant, second_applicant):
    submit(applicant)
    submit(second_applicant, national_id_number="87654321")

    found = ops.get("/api/v1/admin/rider-applications", {"national_id": "87654321"}).json()
    none = ops.get("/api/v1/admin/rider-applications", {"national_id": "11111111"}).json()

    assert [a["id"] for a in found] == [second_applicant.user.pk]
    assert none == []
