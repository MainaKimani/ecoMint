import pytest
from django.contrib.auth import authenticate
from django.core.exceptions import ValidationError
from django.db import IntegrityError

from apps.accounts.models import AdminProfile, User

pytestmark = pytest.mark.django_db


def make_user(email="Jane@Example.com", role=User.Role.MINTER, **fields):
    return User.objects.create_user(email, "a-long-password", name="Jane", role=role, **fields)


def test_email_is_stored_lower_case_and_unique_regardless_of_case():
    user = make_user()
    assert user.email == "jane@example.com"
    with pytest.raises(IntegrityError):
        make_user("JANE@example.COM")


def test_database_refuses_mixed_case_email_written_around_the_model():
    make_user()
    with pytest.raises(IntegrityError):
        User.objects.filter(email="jane@example.com").update(email="Jane@example.com")


def test_two_accounts_may_share_a_phone_number():
    make_user("a@example.com", phone="+254712345678")
    make_user("b@example.com", phone="+254712345678")
    assert User.objects.filter(phone="+254712345678").count() == 2


def test_phone_must_be_e164():
    user = User(email="c@example.com", name="C", role=User.Role.MINTER, phone="0712345678")
    with pytest.raises(ValidationError):
        user.full_clean(exclude=["password"])


def test_role_cannot_change_after_creation():
    user = make_user()
    user.role = User.Role.ADMIN
    with pytest.raises(ValueError):
        user.save()


def test_sign_in_is_case_insensitive_and_blocked_when_suspended():
    user = make_user()
    assert authenticate(username="JANE@EXAMPLE.COM", password="a-long-password") == user
    user.status = User.Status.SUSPENDED
    user.save()
    assert authenticate(username="jane@example.com", password="a-long-password") is None


def test_pending_rider_can_still_sign_in():
    make_user("rider@example.com", role=User.Role.RIDER, status=User.Status.PENDING_APPROVAL)
    assert authenticate(username="rider@example.com", password="a-long-password") is not None


def test_superuser_is_a_super_admin():
    user = User.objects.create_superuser("dev@example.com", "a-long-password", name="Dev")
    assert user.role == User.Role.ADMIN
    assert user.admin_profile.admin_role == AdminProfile.AdminRole.SUPER
