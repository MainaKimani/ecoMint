"""Where EcoMint collects. A region is an area drawn on the map; every pickup inside it
goes to the region's hub on the region's collection days. Pins outside every region
can register interest, which tells Admins where to open next."""

from django.conf import settings
from django.contrib.gis.db import models

from apps.hubs.models import Hub


class Region(models.Model):
    """A collection area, e.g. Ruaka. Boundaries never overlap, so a pin belongs to at
    most one region (checked when a region is saved, see regions.services)."""

    name = models.CharField(max_length=80, unique=True)
    # Plain geometry in WGS 84 (lng/lat) rather than geography: PostGIS answers
    # "does this area contain the pin" and "do these areas overlap" only for geometry.
    # Regions are a few km across, so the flat-earth maths is accurate enough.
    boundary = models.MultiPolygonField(srid=4326)
    # Where this region's loads are delivered. PROTECT: a hub that regions send to
    # can't be deleted (hubs are only ever deactivated anyway).
    hub = models.ForeignKey(Hub, on_delete=models.PROTECT, related_name="regions")
    # Off until an Admin switches it on, so a half-set-up region (no schedule yet)
    # never takes bookings.
    active = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class AreaInterest(models.Model):
    """A Minter's request to hear when EcoMint reaches a pin outside every region (the
    app's "Notify me when you're in my area"). Demand data for choosing the next
    regions; the email is who to tell when one opens."""

    location = models.PointField(geography=True)
    email = models.EmailField()
    # The place name the app showed (from the map's address lookup), e.g. "Thika".
    # Free text for Admins reading the list; the point is what counts.
    area_name = models.CharField(max_length=120, blank=True)
    # Who asked, when signed in. SET_NULL keeps the demand data if the account goes.
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.email} ({self.area_name or 'unnamed area'})"
