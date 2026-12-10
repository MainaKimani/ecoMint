import pytest
from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured

from config import encryption


@pytest.fixture(autouse=True)
def fresh_keys():
    # Keys are read once and cached; tests that change them must start clean.
    encryption._fernet.cache_clear()
    yield
    encryption._fernet.cache_clear()


def test_round_trip_and_ciphertext_differs_each_time():
    first, second = encryption.encrypt("12345678"), encryption.encrypt("12345678")

    assert first != second  # can't be matched against guesses
    assert "12345678" not in first
    assert encryption.decrypt(first) == "12345678"


def test_rotated_keys_still_read_old_values(settings):
    old = encryption.encrypt("12345678")
    settings.FIELD_ENCRYPTION_KEYS = (
        f"{Fernet.generate_key().decode()},{settings.FIELD_ENCRYPTION_KEYS}"
    )
    encryption._fernet.cache_clear()

    assert encryption.decrypt(old) == "12345678"


def test_wrong_key_fails_loudly(settings):
    token = encryption.encrypt("12345678")
    settings.FIELD_ENCRYPTION_KEYS = Fernet.generate_key().decode()
    encryption._fernet.cache_clear()

    with pytest.raises(ImproperlyConfigured):
        encryption.decrypt(token)
