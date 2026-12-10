from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .holders import HolderOutSerializer, describe_holder
from .models import KitItem


class KitItemSerializer(serializers.ModelSerializer):
    holder = serializers.SerializerMethodField()

    class Meta:
        model = KitItem
        fields = ["id", "kind", "serial", "notes", "status", "holder", "issued_at", "returned_at"]
        read_only_fields = ["id", "holder", "issued_at", "returned_at"]

    @extend_schema_field(HolderOutSerializer(allow_null=True))
    def get_holder(self, item):
        return describe_holder(item.rider, item.hub)

    def validate_status(self, value):
        # "issued" is reached only through the issue step, which records the holder.
        if value == KitItem.Status.ISSUED:
            raise serializers.ValidationError("Use issue to give an item to a rider or hub.")
        return value


class ReturnSerializer(serializers.Serializer):
    to_repair = serializers.BooleanField(
        default=False, help_text="It came back damaged: send it to repair, not stock."
    )
