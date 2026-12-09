import pytest


@pytest.fixture(autouse=True)
def fast_password_hasher(settings):
    # Argon2 is deliberately slow; production keeps it, tests don't need it.
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(autouse=True)
def clear_rate_limit_counters():
    # Counters live in Redis and would otherwise carry over between tests.
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()
