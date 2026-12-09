"""Staging and production. The two differ only in their environment files on the VPS."""

from .base import *  # noqa: F403

# Caddy terminates HTTPS and forwards the original scheme.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
BEHIND_PROXY = True
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 60 * 60 * 24 * 365
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
# /healthz is called over plain HTTP inside the Docker network by deploy checks.
SECURE_REDIRECT_EXEMPT = [r"^healthz$"]
