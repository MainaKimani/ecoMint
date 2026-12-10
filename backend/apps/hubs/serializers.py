from django.contrib.gis.geos import Point
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import Hub

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class LatLngSerializer(serializers.Serializer):
    lat = serializers.FloatField(min_value=-90, max_value=90)
    lng = serializers.FloatField(min_value=-180, max_value=180)


@extend_schema_field(LatLngSerializer)
class LatLngField(serializers.Field):
    """A map point as {"lat": ..., "lng": ...}."""

    def to_internal_value(self, data):
        values = LatLngSerializer(data=data)
        values.is_valid(raise_exception=True)
        return Point(values.validated_data["lng"], values.validated_data["lat"], srid=4326)

    def to_representation(self, value):
        return {"lat": value.y, "lng": value.x}


class DayHoursSerializer(serializers.Serializer):
    open = serializers.TimeField(format="%H:%M", input_formats=["%H:%M"])
    close = serializers.TimeField(format="%H:%M", input_formats=["%H:%M"])

    def validate(self, attrs):
        if attrs["open"] >= attrs["close"]:
            raise serializers.ValidationError("Closing time must be after opening time.")
        return attrs


class OpeningHoursSerializer(serializers.Serializer):
    """One opening period per weekday; a day left out is closed."""

    mon = DayHoursSerializer(required=False)
    tue = DayHoursSerializer(required=False)
    wed = DayHoursSerializer(required=False)
    thu = DayHoursSerializer(required=False)
    fri = DayHoursSerializer(required=False)
    sat = DayHoursSerializer(required=False)
    sun = DayHoursSerializer(required=False)

    def to_internal_value(self, data):
        if isinstance(data, dict) and (unknown := set(data) - set(WEEKDAYS)):
            raise serializers.ValidationError(f"Unknown days: {', '.join(sorted(unknown))}.")
        values = super().to_internal_value(data)
        # Stored as JSON, so keep times as "HH:MM" strings.
        return {
            day: {k: t.strftime("%H:%M") for k, t in hours.items()} for day, hours in values.items()
        }

    def to_representation(self, value):
        return value


class HubSerializer(serializers.ModelSerializer):
    location = LatLngField()
    opening_hours = OpeningHoursSerializer(required=False)

    class Meta:
        model = Hub
        fields = ["id", "name", "address", "location", "opening_hours", "capacity", "active"]
        read_only_fields = ["id"]
