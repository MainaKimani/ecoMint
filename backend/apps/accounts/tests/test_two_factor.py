import time

import pytest
from django.core import signing
from django_otp.oath import TOTP
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import AdminProfile, RecoveryCode, User
from apps.audit.models import AuditLog

pytestmark = pytest.mark.django_db
PASSWORD = "a-long-password-123"


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def admin():
    user = User.objects.create_user("ops@example.com", PASSWORD, name="Ops", role="admin")
    AdminProfile.objects.create(user=user, admin_role="ops")
    return user


def current_code(device: TOTPDevice, offset_steps: int = 0) -> str:
    totp = TOTP(device.bin_key, device.step, device.t0, device.digits, device.drift)
    totp.time = time.time() + offset_steps * device.step
    return f"{totp.token():06d}"


def password_step(api, client="mobile"):
    response = api.post(
        "/api/v1/auth/sign-in", {"email": "ops@example.com", "password": PASSWORD, "client": client}
    )
    assert response.status_code == 200
    return response.data


def set_up_authenticator(api):
    challenge = password_step(api)["challenge"]
    setup = api.post("/api/v1/auth/two-factor/setup", {"challenge": challenge})
    assert setup.status_code == 200
    assert setup.data["otpauth_uri"].startswith("otpauth://totp/EcoMint")
    device = TOTPDevice.objects.get(confirmed=False)
    confirm = api.post(
        "/api/v1/auth/two-factor/setup/confirm",
        {"challenge": challenge, "code": current_code(device), "client": "mobile"},
    )
    assert confirm.status_code == 200
    return confirm.data, TOTPDevice.objects.get(pk=device.pk)


def test_first_sign_in_sets_up_the_authenticator_and_returns_two_factor_tokens(api, admin):
    assert password_step(api)["two_factor"] == "setup"
    data, device = set_up_authenticator(api)
    assert device.confirmed
    assert AccessToken(data["access"])["2fa"] is True
    assert len(data["recovery_codes"]) == 10
    assert AuditLog.objects.filter(action="account.two_factor_enabled").exists()

    api.credentials(HTTP_AUTHORIZATION=f"Bearer {data['access']}")
    assert api.post("/api/v1/admin/invites", {}).status_code == 400  # past the role check


def test_recovery_codes_are_stored_only_as_hashes(api, admin):
    data, _ = set_up_authenticator(api)
    stored = set(RecoveryCode.objects.values_list("code_hash", flat=True))
    assert not stored & set(data["recovery_codes"])


def test_later_sign_ins_need_a_code(api, admin):
    _, device = set_up_authenticator(api)
    step = password_step(api)
    assert step["two_factor"] == "verify"
    verify = api.post(
        "/api/v1/auth/two-factor/verify",
        {"challenge": step["challenge"], "code": current_code(device, 1), "client": "mobile"},
    )
    assert verify.status_code == 200
    assert AccessToken(verify.data["access"])["2fa"] is True


def test_a_code_cannot_be_used_twice(api, admin):
    _, device = set_up_authenticator(api)
    step = password_step(api)
    body = {"challenge": step["challenge"], "code": current_code(device, 1), "client": "mobile"}
    assert api.post("/api/v1/auth/two-factor/verify", body).status_code == 200
    assert api.post("/api/v1/auth/two-factor/verify", body).status_code == 400


def test_wrong_codes_slow_down_further_attempts(api, admin):
    _, device = set_up_authenticator(api)
    step = password_step(api)
    wrong = {"challenge": step["challenge"], "code": "000000", "client": "mobile"}
    assert api.post("/api/v1/auth/two-factor/verify", wrong).status_code == 400
    # Even the right code is refused while the slow-down lasts.
    right = {**wrong, "code": current_code(device, 1)}
    response = api.post("/api/v1/auth/two-factor/verify", right)
    assert response.status_code == 429
    assert response.data["error"]["code"] == "too_many_attempts"


def test_recovery_code_works_once(api, admin):
    data, _ = set_up_authenticator(api)
    code = data["recovery_codes"][0]
    step = password_step(api)
    body = {"challenge": step["challenge"], "code": code.upper(), "client": "mobile"}
    assert api.post("/api/v1/auth/two-factor/verify", body).status_code == 200
    TOTPDevice.objects.update(throttling_failure_count=0)
    step = password_step(api)
    body["challenge"] = step["challenge"]
    assert api.post("/api/v1/auth/two-factor/verify", body).status_code == 400


def test_challenge_is_void_after_a_password_change_or_tampering(api, admin):
    challenge = password_step(api)["challenge"]
    admin.set_password("another-long-password-1")
    admin.save()
    response = api.post("/api/v1/auth/two-factor/setup", {"challenge": challenge})
    assert response.status_code == 401
    assert response.data["error"]["code"] == "challenge_invalid"

    forged = signing.dumps({"u": admin.pk, "p": "x"}, salt="wrong-salt")
    assert api.post("/api/v1/auth/two-factor/setup", {"challenge": forged}).status_code == 401


def test_setup_cannot_replace_a_confirmed_authenticator(api, admin):
    set_up_authenticator(api)
    challenge = password_step(api)["challenge"]
    response = api.post("/api/v1/auth/two-factor/setup", {"challenge": challenge})
    assert response.status_code == 409


def test_console_two_factor_sign_in_sets_the_cookie(api, admin):
    _, device = set_up_authenticator(api)
    step = password_step(api, client="console")
    verify = api.post(
        "/api/v1/auth/two-factor/verify",
        {"challenge": step["challenge"], "code": current_code(device, 1), "client": "console"},
    )
    assert "refresh" not in verify.data
    rotated = api.post("/api/v1/auth/refresh")
    assert AccessToken(rotated.data["access"])["2fa"] is True  # kept through rotation
