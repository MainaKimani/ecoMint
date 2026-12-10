from django.contrib.gis.db import models


class Hub(models.Model):
    """A collection hub, onboarded by an Admin. A new hub starts inactive and receives
    trips only once an Admin marks it active.

    opening_hours maps weekday to one opening period; days left out are closed:
        {"mon": {"open": "08:00", "close": "17:00"}, "sat": {"open": "09:00", "close": "13:00"}}
    """

    name = models.CharField(max_length=120, unique=True)
    address = models.CharField(max_length=255)
    location = models.PointField(geography=True)
    opening_hours = models.JSONField(default=dict, blank=True)
    capacity = models.PositiveIntegerField(null=True, blank=True)
    active = models.BooleanField(default=False)

    def __str__(self):
        return self.name
