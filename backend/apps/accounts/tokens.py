"""Issuing, rotating and revoking JWTs.

Two kinds of client sign in:
- mobile: the refresh token (30 days) is returned in the body and kept in secure storage.
- console: the refresh token (12 hours) goes in an HttpOnly cookie scoped to the auth
  endpoints, so page scripts never see it; the access token lives only in memory.

Refresh tokens rotate on every use and the old one is blacklisted, so a stolen token stops
working once either party uses it. Tokens also carry a hash of the password hash
(CHECK_REVOKE_TOKEN), so a password change ends every session.
"""

from django.conf import settings
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.utils import get_md5_hash_password

from config.api import ApiError

from .claims import TWO_FACTOR_CLAIM
from .models import User

MOBILE = "mobile"
CONSOLE = "console"
CLIENTS = (MOBILE, CONSOLE)
CLIENT_CLAIM = "client"
REFRESH_COOKIE_PATH = "/api/v1/auth/"


def _apply_lifetime(refresh: RefreshToken) -> None:
    if refresh.get(CLIENT_CLAIM) == CONSOLE:
        refresh.set_exp(lifetime=settings.CONSOLE_REFRESH_LIFETIME)
    else:
        refresh.set_exp()


def issue(user: User, client: str, *, two_factor: bool = False) -> RefreshToken:
    """two_factor=True only after a TOTP or recovery code was checked (accounts.two_factor).
    The claim is copied to every access token and kept through rotation."""
    refresh = RefreshToken.for_user(user)
    refresh[CLIENT_CLAIM] = client
    refresh["role"] = user.role
    if two_factor:
        refresh[TWO_FACTOR_CLAIM] = True
    _apply_lifetime(refresh)
    return refresh


def _invalid() -> ApiError:
    return ApiError("token_invalid", "Your session has ended. Please sign in again.", 401)


def rotate(raw_refresh: str) -> RefreshToken:
    """Checks a refresh token and returns its replacement, blacklisting the old one."""
    try:
        refresh = RefreshToken(raw_refresh)  # checks signature, expiry and blacklist
    except TokenError as exc:
        raise _invalid() from exc

    user = User.objects.filter(pk=refresh.get(api_settings.USER_ID_CLAIM)).first()
    if user is None or not user.is_active:
        raise _invalid()
    if refresh.get(api_settings.REVOKE_TOKEN_CLAIM) != get_md5_hash_password(user.password):
        raise _invalid()  # the password changed after this token was issued

    refresh.blacklist()
    refresh.set_jti()
    refresh.set_iat()
    _apply_lifetime(refresh)
    refresh.outstand()
    return refresh


def revoke(raw_refresh: str) -> None:
    """Logout. An already invalid token is fine: the session is over either way."""
    try:
        RefreshToken(raw_refresh).blacklist()
    except TokenError:
        pass


def set_refresh_cookie(response, refresh: RefreshToken) -> None:
    response.set_cookie(
        settings.REFRESH_COOKIE_NAME,
        str(refresh),
        max_age=int(settings.CONSOLE_REFRESH_LIFETIME.total_seconds()),
        path=REFRESH_COOKIE_PATH,
        secure=settings.REFRESH_COOKIE_SECURE,
        httponly=True,
        samesite="Strict",
    )


def clear_refresh_cookie(response) -> None:
    response.delete_cookie(
        settings.REFRESH_COOKIE_NAME, path=REFRESH_COOKIE_PATH, samesite="Strict"
    )
