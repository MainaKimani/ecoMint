from django.contrib import admin
from django.urls import include, path

from .health import healthz

urlpatterns = [
    path("healthz", healthz),
    path("api/v1/", include("apps.accounts.urls")),
    path("admin/", admin.site.urls),
]
