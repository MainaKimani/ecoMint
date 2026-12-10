"""Limits on repeated attempts: sign-in, sending codes and links, and checking codes.

Counters live in Redis in fixed windows. Keys hold a hash of the email or IP, never the
value itself. A limit that is hit answers 429 with code `too_many_attempts` and a
Retry-After header.

Per-IP limits are generous on purpose: Kenyan mobile networks put many phones behind one
IP address, so a tight per-IP limit would lock out unrelated people. The per-account
limits do the real work.
"""

import hashlib
from dataclasses import dataclass

from django.core.cache import cache
from rest_framework.exceptions import Throttled


@dataclass(frozen=True)
class Limit:
    name: str
    attempts: int
    window_seconds: int


# Every attempt to sign in from one IP address.
SIGN_IN_IP = Limit("sign_in_ip", 30, 5 * 60)
# Wrong passwords for one email. Reaching the limit locks that email's sign-in for the window.
SIGN_IN_FAILURES = Limit("sign_in_failures", 5, 15 * 60)
# Password reset emails for one address, and requests from one IP.
RESET_EMAIL = Limit("reset_email", 3, 60 * 60)
RESET_IP = Limit("reset_ip", 20, 60 * 60)
# Two-factor code checks for one account (on top of django-otp's own slow-down), and per IP.
CODE_CHECK_ACCOUNT = Limit("code_check_account", 10, 15 * 60)
CODE_CHECK_IP = Limit("code_check_ip", 30, 5 * 60)
# Using one-time links (invite lookup/accept, password reset confirm) from one IP.
LINK_IP = Limit("link_ip", 30, 60 * 60)
# New accounts from one IP. Generous because a whole estate may share one mobile
# network address; it stops scripted mass sign-ups, not people.
SIGN_UP_IP = Limit("sign_up_ip", 20, 60 * 60)


class TooManyAttempts(Throttled):
    error_code = "too_many_attempts"
    default_detail = "Too many attempts. Please wait and try again."


def _key(limit: Limit, value) -> str:
    digest = hashlib.sha256(str(value).strip().lower().encode()).hexdigest()[:32]
    return f"rl:{limit.name}:{digest}"


def _count(limit: Limit, value) -> int:
    return cache.get(_key(limit, value), 0)


def _increment(limit: Limit, value) -> int:
    key = _key(limit, value)
    cache.add(key, 0, timeout=limit.window_seconds)  # starts the window if there is none
    try:
        return cache.incr(key)
    except ValueError:  # the window expired between add and incr
        cache.set(key, 1, timeout=limit.window_seconds)
        return 1


def consume(limit: Limit, value) -> None:
    """Counts an attempt and refuses it once the limit is passed."""
    if value is not None and _increment(limit, value) > limit.attempts:
        raise TooManyAttempts(wait=limit.window_seconds)


def ensure_not_locked(limit: Limit, value) -> None:
    """Refuses while `value` has reached the limit, without counting this attempt."""
    if value is not None and _count(limit, value) >= limit.attempts:
        raise TooManyAttempts(wait=limit.window_seconds)


def record_failure(limit: Limit, value) -> None:
    if value is not None:
        _increment(limit, value)


def reset(limit: Limit, value) -> None:
    cache.delete(_key(limit, value))
