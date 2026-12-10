"""Signed upload forms and the ownership check. No MinIO is needed: signing is local,
and the "is the file there" check is replaced where a test needs it."""

import pytest
from rest_framework import serializers
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.accounts.tests.conftest import access_token
from apps.uploads import services

pytestmark = pytest.mark.django_db


@pytest.fixture
def applicant():
    user = User.objects.create_user(
        "rider@example.com", "pw", name="R", role="rider", status="pending_approval"
    )
    client = APIClient()
    client.force_authenticate(user, token=access_token(user))
    client.user = user
    return client


def test_upload_form_is_signed_for_the_callers_own_key(applicant):
    response = applicant.post(
        "/api/v1/uploads",
        {"purpose": "rider_document", "content_type": "image/jpeg"},
        format="json",
    )

    assert response.status_code == 201
    body = response.json()
    assert body["key"].startswith(f"rider-documents/{applicant.user.pk}/")
    assert body["key"].endswith(".jpg")
    # Signed for the public address, with the key and content type pinned.
    assert body["url"] == "http://localhost:9100/ecomint-private"
    assert body["fields"]["key"] == body["key"]
    assert body["fields"]["Content-Type"] == "image/jpeg"
    assert {"policy", "x-amz-signature"} <= set(body["fields"])
    assert body["expires_in"] == 300


def test_only_images_can_be_uploaded(applicant):
    response = applicant.post(
        "/api/v1/uploads",
        {"purpose": "rider_document", "content_type": "application/pdf"},
        format="json",
    )

    assert response.status_code == 400
    assert "content_type" in response.json()["error"]["fields"]


def test_check_owned_accepts_the_callers_uploaded_file(monkeypatch):
    user = User(pk=7)
    monkeypatch.setattr(services.storage, "exists", lambda key: True)

    assert services.check_owned("rider_document", user, "rider-documents/7/a.jpg")


@pytest.mark.parametrize(
    "key,uploaded",
    [
        ("rider-documents/8/a.jpg", True),  # someone else's
        ("rider-documents/70/a.jpg", True),  # prefix of another id must not match
        ("other/7/a.jpg", True),  # another purpose
        ("rider-documents/7/a.jpg", False),  # form issued but nothing uploaded
    ],
)
def test_check_owned_refuses_other_files(monkeypatch, key, uploaded):
    monkeypatch.setattr(services.storage, "exists", lambda key: uploaded)

    with pytest.raises(serializers.ValidationError):
        services.check_owned("rider_document", User(pk=7), key)


def test_each_purpose_has_its_own_uploaders(applicant):
    """A rider applicant may upload documents but not rate agreements."""
    response = applicant.post(
        "/api/v1/uploads",
        {"purpose": "rate_agreement", "content_type": "image/jpeg"},
        format="json",
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "permission_denied"
