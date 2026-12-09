"""Two-factor sign-in (TOTP) for Admins and Hub Leads.

Sign-in is two steps for these accounts:
1. Email + password → a short-lived *challenge* (no tokens yet).
2. Challenge + a 6-digit code from an authenticator app (or a recovery code) → tokens.
Accounts with no confirmed authenticator use the challenge to set one up instead.

Tokens issued this way carry the claim TWO_FACTOR_CLAIM; the permission checks refuse
Admin and Hub Lead requests whose token lacks it.
"""

import hashlib
import secrets

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework_simplejwt.utils import get_md5_hash_password

from config import ratelimit
from config.api import ApiError

from .claims import TWO_FACTOR_CLAIM  # noqa: F401 - re-exported for callers
from .models import RecoveryCode, User

RECOVERY_CODE_COUNT = 10
_SALT = "accounts.two_factor.challenge"


def has_authenticator(user: User) -> bool:
    return TOTPDevice.objects.filter(user=user, confirmed=True).exists()


def make_challenge(user: User) -> str:
    # Includes a fingerprint of the password hash, so a password change voids it.
    return signing.dumps({"u": user.pk, "p": get_md5_hash_password(user.password)}, salt=_SALT)


def read_challenge(challenge: str) -> User:
    try:
        data = signing.loads(challenge, salt=_SALT, max_age=settings.TWO_FACTOR_CHALLENGE_SECONDS)
    except signing.BadSignature as exc:  # includes expiry
        raise ApiError("challenge_invalid", "Sign in again to continue.", 401) from exc
    user = User.objects.filter(pk=data.get("u")).first()
    if user is None or not user.is_active or data.get("p") != get_md5_hash_password(user.password):
        raise ApiError("challenge_invalid", "Sign in again to continue.", 401)
    return user


def start_setup(user: User) -> TOTPDevice:
    """A new unconfirmed authenticator. Replaces any earlier unfinished setup."""
    if has_authenticator(user):
        raise ApiError("two_factor_already_set_up", "Two-factor sign-in is already set up.", 409)
    TOTPDevice.objects.filter(user=user, confirmed=False).delete()
    return TOTPDevice.objects.create(user=user, name="Authenticator app", confirmed=False)


def _hash(code: str) -> str:
    return hashlib.sha256(code.replace("-", "").strip().lower().encode()).hexdigest()


def _new_recovery_codes(user: User) -> list[str]:
    RecoveryCode.objects.filter(user=user).delete()
    codes = [f"{secrets.token_hex(4)}-{secrets.token_hex(4)}" for _ in range(RECOVERY_CODE_COUNT)]
    RecoveryCode.objects.bulk_create(RecoveryCode(user=user, code_hash=_hash(c)) for c in codes)
    return codes


def _too_many_attempts(device: TOTPDevice) -> ratelimit.TooManyAttempts:
    _, details = device.verify_is_allowed()
    wait = 1
    if details and details.get("locked_until"):
        wait = max(1, int((details["locked_until"] - timezone.now()).total_seconds()) + 1)
    return ratelimit.TooManyAttempts(wait=wait, detail="Too many wrong codes. Wait and try again.")


def confirm_setup(user: User, code: str) -> list[str]:
    """Confirms the authenticator with a first code and returns fresh recovery codes."""
    with transaction.atomic():
        device = TOTPDevice.objects.select_for_update().filter(user=user, confirmed=False).first()
        if device is None:
            raise ApiError("two_factor_setup_missing", "Start two-factor setup first.", 409)
        if not device.verify_is_allowed()[0]:
            raise _too_many_attempts(device)
        # A wrong code increments the slow-down; the error is raised after this block
        # commits, so the increment isn't rolled back with it.
        if device.verify_token(code):
            device.confirmed = True
            device.save(update_fields=["confirmed"])
            return _new_recovery_codes(user)
    raise ApiError("code_invalid", "That code is not right. Try the newest one.", 400)


def verify(user: User, code: str) -> None:
    """Checks a 6-digit authenticator code, or a recovery code (used up on success).

    Wrong codes of either kind count towards the authenticator's slow-down, which waits
    1, 2, 4, 8… seconds after successive failures.
    """
    with transaction.atomic():
        device = TOTPDevice.objects.select_for_update().filter(user=user, confirmed=True).first()
        if device is None:
            raise ApiError("two_factor_setup_required", "Set up two-factor sign-in first.", 409)
        if not device.verify_is_allowed()[0]:
            raise _too_many_attempts(device)
        if device.verify_token(code):  # a failure here increments the slow-down
            return
        # Not an authenticator code: try it as a recovery code.
        used = RecoveryCode.objects.filter(
            user=user, code_hash=_hash(code), used_at__isnull=True
        ).update(used_at=timezone.now())
        if used:
            device.throttle_reset()
            return
    # Raised outside the transaction so the slow-down increment above is kept.
    raise ApiError("code_invalid", "That code is not right.", 400)
