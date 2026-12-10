import json

from django.contrib.gis.gdal import GDALException
from django.contrib.gis.geos import GEOSException, GEOSGeometry, MultiPolygon
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.hubs.models import Hub
from apps.hubs.serializers import LatLngField

from .models import Region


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


class LookupSerializer(serializers.Serializer):
    """The region at a pin. `region` is null outside every region that is taking
    bookings: the app then offers "notify me"."""

    region = LookupRegionSerializer(allow_null=True)


class AreaInterestSerializer(serializers.Serializer):
    location = LatLngField()
    email = serializers.EmailField()
    area_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
