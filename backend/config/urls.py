from django.contrib import admin
from django.urls import include, path
from django_otp.admin import OTPAdminSite

from .health import healthz

# The developer-only Django admin asks for a TOTP code as well as a password.
admin.site.__class__ = OTPAdminSite

urlpatterns = [
    path("healthz", healthz),
    path("api/v1/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.hubs.urls")),
    path("api/v1/", include("apps.catalogue.urls")),
    path("api/v1/", include("apps.regions.urls")),
    path("api/v1/", include("apps.uploads.urls")),
    path("api/v1/", include("apps.trips.urls")),
    path("api/v1/", include("apps.pickups.urls")),
    path("api/v1/", include("apps.kit.urls")),
    path("admin/", admin.site.urls),
]
