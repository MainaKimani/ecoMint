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


class Weekday(models.TextChoices):
    """Same day names as hub opening hours. Order matters: index = date.weekday()."""

    MON = "mon"
    TUE = "tue"
    WED = "wed"
    THU = "thu"
    FRI = "fri"
    SAT = "sat"
    SUN = "sun"


WEEKDAY_ORDER = [day.value for day in Weekday]


class CollectionSchedule(models.Model):
    """A region's regular collection day, e.g. Ruaka every Wednesday 9 am–5 pm,
    booking closes 15 hours before (6 pm on Tuesday). Collection days are generated
    from these, see regions.schedules."""

    region = models.ForeignKey(Region, on_delete=models.CASCADE, related_name="schedules")
    weekday = models.CharField(max_length=3, choices=Weekday.choices)
    # Local (Nairobi) times: the window the rider visits in.
    window_start = models.TimeField()
    window_end = models.TimeField()
    # Booking closes this many hours before window_start. That is when the day's
    # pickups become the rider's trip.
    cutoff_hours_before = models.PositiveSmallIntegerField()
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["region", "weekday"]
        constraints = [
            # Two schedules on one weekday would make two collection days on one date.
            models.UniqueConstraint(fields=["region", "weekday"], name="schedule_one_per_weekday")
        ]

    def __str__(self):
        return f"{self.region} every {self.get_weekday_display()}"


class CollectionDay(models.Model):
    """One date a region is collected, which Minters book onto. Made from a schedule,
    or added by an Admin as a one-off extra. A pickup is booked onto exactly one."""

    class Status(models.TextChoices):
        OPEN = "open"
        CLOSED = "closed"  # set when the cutoff turns the day's pickups into trips
        SKIPPED = "skipped"  # an Admin cancelled it, e.g. a public holiday

    class Source(models.TextChoices):
        SCHEDULE = "schedule"
        EXTRA = "extra"

    region = models.ForeignKey(Region, on_delete=models.CASCADE, related_name="collection_days")
    date = models.DateField()
    # Copied from the schedule when the day is made, so a later schedule change
    # doesn't silently move a day Minters have already booked.
    window_start = models.TimeField()
    window_end = models.TimeField()
    cutoff_at = models.DateTimeField()
    status = models.CharField(max_length=7, choices=Status.choices, default=Status.OPEN)
    source = models.CharField(max_length=8, choices=Source.choices)

    class Meta:
        ordering = ["date"]
        constraints = [
            # One collection per region per date; also lets the nightly job insert
            # "if missing" safely while an Admin edits the schedule.
            models.UniqueConstraint(fields=["region", "date"], name="collection_day_one_per_date")
        ]

    def __str__(self):
        return f"{self.region} {self.date} ({self.status})"


class RegionRider(models.Model):
    """A rider assigned to collect in a region. A rider may cover several regions, and
    a region may have several riders (Admins split a busy day between them). The
    primary rider gets the region's trip by default."""

    region = models.ForeignKey(Region, on_delete=models.CASCADE, related_name="rider_links")
    rider = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="region_links"
    )
    is_primary = models.BooleanField(default=False)
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["region", "-is_primary", "assigned_at"]
        constraints = [
            models.UniqueConstraint(fields=["region", "rider"], name="region_rider_once"),
            # At most one primary per region, enforced by the database.
            models.UniqueConstraint(
                fields=["region"],
                condition=models.Q(is_primary=True),
                name="region_one_primary_rider",
            ),
        ]

    def __str__(self):
        return f"{self.rider} in {self.region}{' (primary)' if self.is_primary else ''}"
