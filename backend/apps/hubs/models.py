from django.contrib.gis.db import models


class Hub(models.Model):
    """A collection hub. Created here so Hub Agent accounts can belong to one;
    Admin screens for managing hubs come with the set-up phase."""

    name = models.CharField(max_length=120, unique=True)
    address = models.CharField(max_length=255)
    location = models.PointField(geography=True)
    opening_hours = models.JSONField(default=dict, blank=True)
    capacity = models.PositiveIntegerField(null=True, blank=True)
    active = models.BooleanField(default=True)

    def __str__(self):
        return self.name
