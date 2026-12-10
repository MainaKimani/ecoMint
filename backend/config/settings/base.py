"""Settings shared by every environment. Secrets and hosts come from environment variables."""

import os
from datetime import timedelta
from pathlib import Path

from celery.schedules import crontab
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None:
        raise ImproperlyConfigured(f"Environment variable {name} is not set")
    return value


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.gis",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "apps.accounts",
    "apps.audit",
    "apps.catalogue",
    "apps.regions",
    "apps.uploads",
    "apps.pickups",
    "apps.trips",
    "apps.hubs",
    "apps.payments",
    "apps.kit",
    "apps.notifications",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.contrib.gis.db.backends.postgis",
        "NAME": env("POSTGRES_DB", "ecomint"),
        "USER": env("POSTGRES_USER", "ecomint"),
        "PASSWORD": env("POSTGRES_PASSWORD"),
        "HOST": env("POSTGRES_HOST", "db"),
        "PORT": env("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REDIS_URL = env("REDIS_URL", "redis://redis:6379/0")

# True when Caddy sits in front and sets X-Forwarded-For (staging and production).
BEHIND_PROXY = False

# Attempt counters for the rate limits (config.ratelimit). Redis database 1; 0 is Celery's.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": env("CACHE_URL", "redis://redis:6379/1"),
    }
}

AUTH_USER_MODEL = "accounts.User"
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en"
TIME_ZONE = "Africa/Nairobi"
USE_I18N = True
USE_TZ = True  # stored in UTC, shown in Nairobi time

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        # Endpoints are closed unless a view opens them deliberately. Views narrow this
        # with the role classes in apps.accounts.permissions.
        "apps.accounts.permissions.ActiveAccount",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "config.api.exception_handler",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=30),  # mobile; the console gets 12 h (accounts.tokens)
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    # Tokens carry a hash of the password hash, so changing the password ends every session.
    "CHECK_REVOKE_TOKEN": True,
}
CONSOLE_REFRESH_LIFETIME = timedelta(hours=12)
REFRESH_COOKIE_NAME = "ecomint_refresh"
REFRESH_COOKIE_SECURE = True

# Password reset links: one-time, valid for one hour.
PASSWORD_RESET_TIMEOUT = 60 * 60
PASSWORD_RESET_URL = env("PASSWORD_RESET_URL", "http://localhost:4200/reset-password")
INVITE_URL = env("INVITE_URL", "http://localhost:4200/accept-invite")
INVITE_LIFETIME = timedelta(hours=72)

# Two-factor sign-in (TOTP). The sign-in challenge between password and code lasts 5 minutes.
OTP_TOTP_ISSUER = "EcoMint"
TWO_FACTOR_CHALLENGE_SECONDS = 5 * 60

EMAIL_BACKEND = env("EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", "localhost")
EMAIL_PORT = int(env("EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env("EMAIL_USE_TLS", "true") == "true"
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "EcoMint <no-reply@localhost>")

# The schema is written to api/openapi.yaml (`make schema`) and the app and console
# clients are generated from that file.
SPECTACULAR_SETTINGS = {
    "TITLE": "EcoMint API",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    # Separate request and response models give generated clients accurate types.
    "COMPONENT_SPLIT_REQUEST": True,
    "ENUM_NAME_OVERRIDES": {
        "UserRoleEnum": "apps.accounts.models.User.Role",
        "InviteRoleEnum": "apps.accounts.models.Invite.Role",
        "AdminRoleEnum": "apps.accounts.models.AdminProfile.AdminRole",
        "UserStatusEnum": "apps.accounts.models.User.Status",
        "PriceListStatusEnum": "apps.catalogue.models.PriceList.Status",
        "RiderApplicationStatusEnum": "apps.accounts.models.RiderProfile.Status",
    },
}

# Field-level encryption keys for personal identifiers; see config/encryption.py.
FIELD_ENCRYPTION_KEYS = env("FIELD_ENCRYPTION_KEYS")
# Key for blind indexes (matching encrypted values). Never change it once data exists.
FIELD_HASH_KEY = env("FIELD_HASH_KEY")

# File storage: MinIO, through the S3 API. One private bucket; nothing in it is public.
# Files are reached only through short-lived presigned URLs (config/storage.py).
# S3_ENDPOINT_URL is how the API reaches MinIO; S3_PUBLIC_URL is the address phones
# and browsers use (files. subdomain in production). URLs are signed for the public one.
S3_ENDPOINT_URL = env("S3_ENDPOINT_URL")
S3_PUBLIC_URL = env("S3_PUBLIC_URL")
S3_ACCESS_KEY = env("S3_ACCESS_KEY")
S3_SECRET_KEY = env("S3_SECRET_KEY")
FILES_BUCKET = env("FILES_BUCKET", "ecomint-private")

CELERY_BROKER_URL = REDIS_URL
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_TIMEZONE = TIME_ZONE
# Periodic jobs, run by the `beat` service. Times are Nairobi time (CELERY_TIMEZONE).
CELERY_BEAT_SCHEDULE = {
    # After midnight, so each night one more day of the 8-week horizon becomes bookable.
    "fill-collection-days": {
        "task": "apps.regions.tasks.fill_collection_days",
        "schedule": crontab(hour=0, minute=30),
    },
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
