"""Who physically holds EcoMint equipment: a rider or a hub. Shared by the kit register
and tag rolls, which are handed out the same way."""

from rest_framework import serializers

from apps.accounts.models import RiderProfile, User
from apps.hubs.models import Hub


class HolderSerializer(serializers.Serializer):
    """Exactly one of `rider` (a rider's user id) or `hub` (a hub id).

    Riders must be approved; hubs may be inactive (kit is often delivered while a new
    hub is still being set up)."""

    rider = serializers.IntegerField(required=False)
    hub = serializers.IntegerField(required=False)

    def validate(self, attrs):
        rider_id, hub_id = attrs.get("rider"), attrs.get("hub")
        if (rider_id is None) == (hub_id is None):
            raise serializers.ValidationError("Give either a rider or a hub.")
        if rider_id is not None:
            rider = User.objects.filter(
                pk=rider_id,
                role=User.Role.RIDER,
                rider_profile__status=RiderProfile.Status.APPROVED,
            ).first()
            if rider is None:
                raise serializers.ValidationError({"rider": "Not an approved rider."})
            return {"rider": rider, "hub": None}
        hub = Hub.objects.filter(pk=hub_id).first()
        if hub is None:
            raise serializers.ValidationError({"hub": "Hub not found."})
        return {"rider": None, "hub": hub}


class HolderOutSerializer(serializers.Serializer):
    """Who holds it, for lists: the kind, id and name, or null when in stock."""

    kind = serializers.ChoiceField(choices=["rider", "hub"])
    id = serializers.IntegerField()
    name = serializers.CharField()


def describe_holder(rider, hub) -> dict | None:
    if rider is not None:
        return {"kind": "rider", "id": rider.pk, "name": rider.name}
    if hub is not None:
        return {"kind": "hub", "id": hub.pk, "name": hub.name}
    return None
