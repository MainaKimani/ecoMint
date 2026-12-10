"""Field-level encryption for personal identifiers (national ID, licence and KRA PIN
numbers).

Values are encrypted with Fernet (AES-128-CBC with an HMAC-SHA256 integrity check)
before they reach the database, so a leaked database dump or backup holds only
ciphertext. The keys live outside the database, in the FIELD_ENCRYPTION_KEYS
environment variable (the VPS's root-only env file in production).

FIELD_ENCRYPTION_KEYS is a comma-separated list of Fernet keys. The first encrypts new
values; all of them can decrypt. To rotate: put a new key first, keep the old ones
after it, and re-save the rows (or leave old rows readable with the old key).

Make a key with:
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

Encrypted fields can't be searched or filtered by value: every encryption of the same
value differs, which is what stops anyone matching ciphertexts against guesses. Where a
value must be matched (spotting a national ID used twice, an Admin searching by ID),
store blind_index(value) next to it: a keyed hash that is the same for the same value.
Its key, FIELD_HASH_KEY, is separate from the encryption keys and must stay fixed:
changing it means recomputing every stored hash.
"""

import hashlib
import hmac
from functools import cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import models


@cache
def _fernet() -> MultiFernet:
    keys = [k.strip() for k in settings.FIELD_ENCRYPTION_KEYS.split(",") if k.strip()]
    if not keys:
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEYS has no keys")
    return MultiFernet([Fernet(key) for key in keys])


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        # Wrong or missing key, or the stored value was changed: never return garbage.
        raise ImproperlyConfigured(
            "An encrypted value can't be read with the configured FIELD_ENCRYPTION_KEYS"
        ) from exc


def blind_index(value: str) -> str:
    """HMAC-SHA256 of `value`, hex. Equal values give equal hashes, so it can be
    indexed and matched; without FIELD_HASH_KEY nobody can test guesses against it
    (a plain hash of an 8-digit ID number would fall to trying all 100 million)."""
    key = settings.FIELD_HASH_KEY.encode()
    return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()


class EncryptedTextField(models.TextField):
    """Text that is stored encrypted and read back as plain text.

    Empty strings stay empty (not encrypted), so an optional field left blank is
    still visibly blank. Lookups other than isnull/exact-empty make no sense on it.
    """

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value in (None, ""):
            return value
        return encrypt(value)

    def from_db_value(self, value, expression, connection):
        if value in (None, ""):
            return value
        return decrypt(value)
