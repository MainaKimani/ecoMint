"""Local development and tests. Safe defaults so the stack starts with no .env file."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "dev-only-not-secret-at-least-32-bytes-long")
os.environ.setdefault("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,api")
os.environ.setdefault("POSTGRES_PASSWORD", "ecomint")
os.environ.setdefault("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")

from .base import *  # noqa: E402,F403

DEBUG = True

# Local HTTP has no TLS, so the refresh cookie can't be marked Secure here.
REFRESH_COOKIE_SECURE = False
