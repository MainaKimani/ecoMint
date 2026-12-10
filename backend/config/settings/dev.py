"""Local development and tests. Safe defaults so the stack starts with no .env file."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "dev-only-not-secret-at-least-32-bytes-long")
os.environ.setdefault("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,api")
os.environ.setdefault("POSTGRES_PASSWORD", "ecomint")
os.environ.setdefault("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
# A throwaway key for local data only. Production keys come from the VPS env file.
os.environ.setdefault("FIELD_ENCRYPTION_KEYS", "p4ASJaSfbP5vINnKJMvLssEIDmm8nCqvvWgHa-_84Og=")
os.environ.setdefault("FIELD_HASH_KEY", "1o2e2_3Tut3FTzly9_hCDywWwwipmXRAMoum-kwqL74")
# The local MinIO from compose.yaml. The API reaches it as `minio`; phones and browsers
# on this machine reach it on localhost (set S3_PUBLIC_URL to your LAN IP for a phone).
os.environ.setdefault("S3_ENDPOINT_URL", "http://minio:9000")
os.environ.setdefault("S3_PUBLIC_URL", "http://localhost:9100")
os.environ.setdefault("S3_ACCESS_KEY", "ecomint")
os.environ.setdefault("S3_SECRET_KEY", "ecomint-dev")

from .base import *  # noqa: E402,F403

DEBUG = True

# Local HTTP has no TLS, so the refresh cookie can't be marked Secure here.
REFRESH_COOKIE_SECURE = False
