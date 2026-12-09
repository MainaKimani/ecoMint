import re
from datetime import datetime, timedelta

import pytest
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core import mail
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import AdminProfile, User

pytestmark = pytest.mark.django_db

PASSWORD = "a-long-password-123"


@pytest.fixture(autouse=True)
def celery_eager(settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True


@pytest.fixture
def request_reset(api, django_capture_on_commit_callbacks):
    """Asks for a reset link; the email task is queued after commit, so run those callbacks."""

    def request(email="jane@example.com"):
        with django_capture_on_commit_callbacks(execute=True):
            return api.post("/api/v1/auth/password-reset", {"email": email})

    return request


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def minter():
    return User.objects.create_user("jane@example.com", PASSWORD, name="Jane", role="minter")


def sign_in(api, email="jane@example.com", password=PASSWORD, client="mobile"):
    return api.post(
        "/api/v1/auth/sign-in", {"email": email, "password": password, "client": client}
    )


def test_mobile_sign_in_returns_both_tokens_and_me_works(api, minter):
    response = sign_in(api, email="JANE@example.com")
    assert response.status_code == 200
    assert set(response.data) == {"access", "refresh"}

    api.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
    me = api.get("/api/v1/me")
    assert me.status_code == 200
    assert me.data["email"] == "jane@example.com"
    assert me.data["role"] == "minter"


def test_wrong_password_and_unknown_email_get_the_same_error(api, minter):
    wrong = sign_in(api, password="nope-nope-nope")
    unknown = sign_in(api, email="ghost@example.com")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.data == unknown.data
    assert wrong.data["error"]["code"] == "invalid_credentials"


def test_suspended_account_cannot_sign_in(api, minter):
    minter.status = User.Status.SUSPENDED
    minter.save()
    assert sign_in(api).status_code == 401


def test_validation_errors_use_the_error_envelope(api):
    response = api.post("/api/v1/auth/sign-in", {"email": "not-an-email"})
    assert response.status_code == 400
    error = response.data["error"]
    assert error["code"] == "invalid"
    assert {"email", "password", "client"} <= set(error["fields"])


def test_endpoints_are_closed_without_a_token(api):
    response = api.get("/api/v1/me")
    assert response.status_code == 401
    assert response.data["error"]["code"] == "not_authenticated"


def test_admin_password_step_returns_a_challenge_not_tokens(api):
    admin = User.objects.create_user("ops@example.com", PASSWORD, name="Ops", role="admin")
    AdminProfile.objects.create(user=admin, admin_role="ops")
    response = sign_in(api, email="ops@example.com", client="console")
    assert response.status_code == 200
    assert response.data["two_factor"] == "setup"
    assert "access" not in response.data and "ecomint_refresh" not in response.cookies


def test_refresh_rotates_and_the_old_token_stops_working(api, minter):
    first = sign_in(api).data["refresh"]
    rotated = api.post("/api/v1/auth/refresh", {"refresh": first})
    assert rotated.status_code == 200
    assert rotated.data["refresh"] != first

    reused = api.post("/api/v1/auth/refresh", {"refresh": first})
    assert reused.status_code == 401
    assert reused.data["error"]["code"] == "token_invalid"


def test_mobile_refresh_lasts_30_days(api, minter):
    refresh = RefreshToken(sign_in(api).data["refresh"])
    lifetime = refresh["exp"] - refresh["iat"]
    assert lifetime == timedelta(days=30).total_seconds()


def test_console_refresh_is_a_12_hour_httponly_cookie_and_stays_12_hours(api, minter):
    response = sign_in(api, client="console")
    assert set(response.data) == {"access"}
    cookie = response.cookies["ecomint_refresh"]
    assert cookie["httponly"] and cookie["samesite"] == "Strict"
    assert cookie["path"] == "/api/v1/auth/"
    first = RefreshToken(cookie.value)
    assert first["exp"] - first["iat"] == timedelta(hours=12).total_seconds()

    rotated = api.post("/api/v1/auth/refresh")  # the client sends the cookie back
    assert rotated.status_code == 200
    second = RefreshToken(rotated.cookies["ecomint_refresh"].value)
    assert second["exp"] - second["iat"] == timedelta(hours=12).total_seconds()


def test_logout_revokes_the_refresh_token(api, minter):
    refresh = sign_in(api).data["refresh"]
    assert api.post("/api/v1/auth/logout", {"refresh": refresh}).status_code == 204
    assert api.post("/api/v1/auth/refresh", {"refresh": refresh}).status_code == 401


def test_console_logout_clears_the_cookie(api, minter):
    sign_in(api, client="console")
    response = api.post("/api/v1/auth/logout")
    assert response.status_code == 204
    assert response.cookies["ecomint_refresh"].value == ""
    assert api.post("/api/v1/auth/refresh").status_code == 401


def test_suspending_an_account_ends_its_refresh(api, minter):
    refresh = sign_in(api).data["refresh"]
    minter.status = User.Status.SUSPENDED
    minter.save()
    assert api.post("/api/v1/auth/refresh", {"refresh": refresh}).status_code == 401


def reset_link_parts():
    body = mail.outbox[-1].body
    return dict(re.findall(r"[?&](uid|token)=([^&\s]+)", body))


def test_password_reset_changes_password_and_ends_existing_sessions(api, minter, request_reset):
    tokens = sign_in(api).data

    assert request_reset("Jane@Example.com").status_code == 202
    assert len(mail.outbox) == 1
    parts = reset_link_parts()

    confirm = api.post(
        "/api/v1/auth/password-reset/confirm", {**parts, "new_password": "brand-new-pass-456"}
    )
    assert confirm.status_code == 204
    assert sign_in(api, password="brand-new-pass-456").status_code == 200

    # Tokens issued before the change no longer work.
    assert api.post("/api/v1/auth/refresh", {"refresh": tokens["refresh"]}).status_code == 401
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    assert api.get("/api/v1/me").status_code == 401


def test_reset_link_works_only_once(api, minter, request_reset):
    request_reset()
    parts = reset_link_parts()
    body = {**parts, "new_password": "brand-new-pass-456"}
    assert api.post("/api/v1/auth/password-reset/confirm", body).status_code == 204
    again = api.post(
        "/api/v1/auth/password-reset/confirm", {**body, "new_password": "x-other-pass-789"}
    )
    assert again.status_code == 400
    assert again.data["error"]["code"] == "reset_link_invalid"


def test_reset_link_expires_after_an_hour(api, minter, request_reset, monkeypatch):
    request_reset()
    parts = reset_link_parts()
    later = datetime.now() + timedelta(hours=1, seconds=1)
    monkeypatch.setattr(PasswordResetTokenGenerator, "_now", lambda self: later)
    response = api.post(
        "/api/v1/auth/password-reset/confirm", {**parts, "new_password": "brand-new-pass-456"}
    )
    assert response.status_code == 400
    assert response.data["error"]["code"] == "reset_link_invalid"


def test_reset_request_does_not_reveal_unknown_emails(request_reset):
    response = request_reset("ghost@example.com")
    assert response.status_code == 202
    assert mail.outbox == []


def test_weak_new_password_is_refused(api, minter, request_reset):
    request_reset()
    response = api.post(
        "/api/v1/auth/password-reset/confirm", {**reset_link_parts(), "new_password": "12345678"}
    )
    assert response.status_code == 400
    assert "new_password" in response.data["error"]["fields"]


def test_password_reset_is_audited(api, minter, request_reset):
    from apps.audit.models import AuditLog

    request_reset()
    api.post(
        "/api/v1/auth/password-reset/confirm",
        {**reset_link_parts(), "new_password": "brand-new-pass-456"},
    )
    entry = AuditLog.objects.get(action="account.password_reset")
    assert entry.actor == minter and entry.object_id == str(minter.pk)
