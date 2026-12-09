import pytest
from django.core import mail
from rest_framework.test import APIClient

from apps.accounts.models import User
from config import ratelimit
from config.ratelimit import Limit

pytestmark = pytest.mark.django_db
PASSWORD = "a-long-password-123"


@pytest.fixture(autouse=True)
def celery_eager(settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def minter():
    return User.objects.create_user("jane@example.com", PASSWORD, name="Jane", role="minter")


def sign_in(api, email="jane@example.com", password=PASSWORD):
    return api.post(
        "/api/v1/auth/sign-in", {"email": email, "password": password, "client": "mobile"}
    )


def assert_limited(response):
    assert response.status_code == 429
    assert response.data["error"]["code"] == "too_many_attempts"
    assert int(response["Retry-After"]) > 0


def test_five_wrong_passwords_lock_the_email_even_for_the_right_one(api, minter):
    for _ in range(5):
        assert sign_in(api, password="wrong-password").status_code == 401
    assert_limited(sign_in(api))


def test_lock_is_per_email_and_ignores_letter_case(api, minter):
    User.objects.create_user("other@example.com", PASSWORD, name="O", role="minter")
    for _ in range(5):
        sign_in(api, email="JANE@example.com", password="wrong-password")
    assert_limited(sign_in(api, email="jane@EXAMPLE.com"))
    assert sign_in(api, email="other@example.com").status_code == 200


def test_unknown_emails_lock_the_same_way(api):
    # Otherwise the lock would reveal which emails have accounts.
    for _ in range(5):
        sign_in(api, email="ghost@example.com")
    assert_limited(sign_in(api, email="ghost@example.com"))


def test_a_successful_sign_in_clears_earlier_failures(api, minter):
    for _ in range(4):
        sign_in(api, password="wrong-password")
    assert sign_in(api).status_code == 200
    for _ in range(4):
        sign_in(api, password="wrong-password")
    assert sign_in(api).status_code == 200


def test_sign_in_attempts_per_ip_are_capped(api, minter, monkeypatch):
    monkeypatch.setattr(ratelimit, "SIGN_IN_IP", Limit("sign_in_ip", 3, 300))
    for _ in range(3):
        assert sign_in(api).status_code == 200
    assert_limited(sign_in(api))


def test_reset_emails_per_address_stop_quietly(api, minter, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        responses = [
            api.post("/api/v1/auth/password-reset", {"email": "jane@example.com"}) for _ in range(5)
        ]
    assert {r.status_code for r in responses} == {202}  # no hint that a limit was hit
    assert len(mail.outbox) == 3


def test_reset_requests_per_ip_are_capped(api, monkeypatch):
    monkeypatch.setattr(ratelimit, "RESET_IP", Limit("reset_ip", 2, 3600))
    for _ in range(2):
        api.post("/api/v1/auth/password-reset", {"email": "x@example.com"})
    assert_limited(api.post("/api/v1/auth/password-reset", {"email": "y@example.com"}))


def test_one_time_link_use_per_ip_is_capped(api, monkeypatch):
    monkeypatch.setattr(ratelimit, "LINK_IP", Limit("link_ip", 2, 3600))
    for _ in range(2):
        assert api.post("/api/v1/auth/invites/lookup", {"token": "guess"}).status_code == 400
    assert_limited(api.post("/api/v1/auth/invites/lookup", {"token": "guess"}))


def test_two_factor_code_checks_per_account_are_capped(api, monkeypatch, settings):
    from apps.accounts import two_factor
    from apps.accounts.models import AdminProfile

    settings.OTP_TOTP_THROTTLE_FACTOR = 0  # isolate this limit from django-otp's slow-down
    monkeypatch.setattr(ratelimit, "CODE_CHECK_ACCOUNT", Limit("code_check_account", 2, 900))
    admin = User.objects.create_user("ops@example.com", PASSWORD, name="Ops", role="admin")
    AdminProfile.objects.create(user=admin, admin_role="ops")
    two_factor.start_setup(admin)
    challenge = two_factor.make_challenge(admin)
    body = {"challenge": challenge, "code": "000000", "client": "mobile"}
    for _ in range(2):
        assert api.post("/api/v1/auth/two-factor/setup/confirm", body).status_code == 400
    assert_limited(api.post("/api/v1/auth/two-factor/setup/confirm", body))


def test_counter_keys_do_not_contain_the_email():
    key = ratelimit._key(ratelimit.SIGN_IN_FAILURES, "jane@example.com")
    assert "jane" not in key and "example" not in key
