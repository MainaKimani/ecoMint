"""Local development and tests. Safe defaults so the stack starts with no .env file."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "dev-only-not-secret")
os.environ.setdefault("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,api")
os.environ.setdefault("POSTGRES_PASSWORD", "ecomint")

from .base import *  # noqa: E402,F403

DEBUG = True
