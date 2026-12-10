import json
from datetime import datetime

from django.contrib.gis.gdal import GDALException
from django.contrib.gis.geos import GEOSException, GEOSGeometry, MultiPolygon
from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.hubs.models import Hub
from apps.hubs.serializers import LatLngField

from .models import CollectionDay, CollectionSchedule, Region, RegionRider
from .schedules import LOCAL, bookable_days


class GeoJsonAreaSerializer(serializers.Serializer):
    """GeoJSON geometry, as map drawing tools produce it. Coordinates are
    [longitude, latitude], GeoJSON's order."""

    type = serializers.ChoiceField(choices=["Polygon", "MultiPolygon"])
    coordinates = serializers.ListField(child=serializers.JSONField())


@extend_schema_field(GeoJsonAreaSerializer)
class GeoJsonAreaField(serializers.Field):
    """A region boundary. Accepts a GeoJSON Polygon or MultiPolygon (a region may be
    in several pieces) and always returns a MultiPolygon."""

    def to_internal_value(self, data):
        shape = GeoJsonAreaSerializer(data=data)
        shape.is_valid(raise_exception=True)
        try:
            geometry = GEOSGeometry(json.dumps(data), srid=4326)
        except (GEOSException, GDALException, ValueError) as exc:
            raise serializers.ValidationError("Not a readable GeoJSON shape.") from exc
        if geometry.geom_type == "Polygon":
            geometry = MultiPolygon(geometry, srid=4326)
        if geometry.empty:
            raise serializers.ValidationError("The area is empty.")
        # Self-crossing outlines (a "bow tie") have no well-defined inside, which
        # would make "is this pin in the region" unreliable.
        if not geometry.valid:
            raise serializers.ValidationError(f"The outline is invalid: {geometry.valid_reason}.")
        return geometry

    def to_representation(self, value):
        return json.loads(value.geojson)


class RegionSerializer(serializers.ModelSerializer):
    boundary = GeoJsonAreaField()
    hub = serializers.PrimaryKeyRelatedField(queryset=Hub.objects.all())

    class Meta:
        model = Region
        fields = ["id", "name", "boundary", "hub", "active"]


class LookupHubSerializer(serializers.ModelSerializer):
    """The hub a region's pickups go to, as the Minter sees it."""

    location = LatLngField()

    class Meta:
        model = Hub
        fields = ["id", "name", "address", "location"]


class LookupRegionSerializer(serializers.ModelSerializer):
    hub = LookupHubSerializer()

    class Meta:
        model = Region
        fields = ["id", "name", "hub"]


class LookupQuerySerializer(serializers.Serializer):
    """?lat=..&lng=.. for the lookup."""

    lat = serializers.FloatField(min_value=-90, max_value=90)
    lng = serializers.FloatField(min_value=-180, max_value=180)


class AreaInterestSerializer(serializers.Serializer):
    location = LatLngField()
    email = serializers.EmailField()
    area_name = serializers.CharField(max_length=120, required=False, allow_blank=True)


class ScheduleSerializer(serializers.ModelSerializer):
    cutoff_hours_before = serializers.IntegerField(
        min_value=0, max_value=7 * 24, help_text="Booking closes this long before the window."
    )

    class Meta:
        model = CollectionSchedule
        fields = [
            "id",
            "region",
            "weekday",
            "window_start",
            "window_end",
            "cutoff_hours_before",
            "active",
        ]
        read_only_fields = ["id", "region"]

    def validate(self, attrs):
        start = attrs.get("window_start", getattr(self.instance, "window_start", None))
        end = attrs.get("window_end", getattr(self.instance, "window_end", None))
        if start and end and start >= end:
            raise serializers.ValidationError({"window_end": "Must be after the window start."})
        return attrs


class CollectionDaySerializer(serializers.ModelSerializer):
    class Meta:
        model = CollectionDay
        fields = ["id", "date", "window_start", "window_end", "cutoff_at", "status", "source"]
        read_only_fields = fields


class ExtraDaySerializer(serializers.ModelSerializer):
    """A one-off day. The cutoff is given as a time, since extra days follow no rule."""

    class Meta:
        model = CollectionDay
        fields = ["date", "window_start", "window_end", "cutoff_at"]

    def validate(self, attrs):
        if attrs["window_start"] >= attrs["window_end"]:
            raise serializers.ValidationError({"window_end": "Must be after the window start."})
        opens = datetime.combine(attrs["date"], attrs["window_start"], tzinfo=LOCAL)
        if attrs["cutoff_at"] > opens:
            raise serializers.ValidationError({"cutoff_at": "Must be before the window starts."})
        if attrs["cutoff_at"] <= timezone.now():
            raise serializers.ValidationError({"cutoff_at": "Must be in the future."})
        return attrs


class DayStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=[CollectionDay.Status.OPEN, CollectionDay.Status.SKIPPED],
        help_text="skipped cancels the day; open restores a skipped one.",
    )


class LookupSerializer(serializers.Serializer):
    """The region at a pin and the days a Minter can book there, soonest first (the
    first is the default; the Minter may pick a later one). `region` is null and
    `collection_days` empty outside every region that is taking bookings: the app
    then offers "notify me"."""

    region = LookupRegionSerializer(allow_null=True)
    collection_days = serializers.SerializerMethodField()

    @extend_schema_field(CollectionDaySerializer(many=True))
    def get_collection_days(self, lookup):
        region = lookup["region"]
        days = bookable_days(region) if region is not None else []
        return CollectionDaySerializer(days, many=True).data


class RegionRiderSerializer(serializers.ModelSerializer):
    """A rider in a region, as listed for Admins."""

    rider = serializers.IntegerField(source="rider_id", read_only=True)
    rider_name = serializers.CharField(source="rider.name", read_only=True)
    rider_phone = serializers.CharField(source="rider.phone", read_only=True)

    class Meta:
        model = RegionRider
        fields = ["rider", "rider_name", "rider_phone", "is_primary", "assigned_at"]
        read_only_fields = fields


class AssignRiderSerializer(serializers.Serializer):
    rider = serializers.IntegerField(help_text="The rider's user id.")
    is_primary = serializers.BooleanField(default=False)


class PrimarySerializer(serializers.Serializer):
    is_primary = serializers.BooleanField()
