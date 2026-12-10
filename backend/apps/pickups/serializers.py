from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.kit.holders import HolderOutSerializer, describe_holder

from .models import Tag, TagRoll
from .tags import MAX_ROLL_SIZE


class TagRollSerializer(serializers.ModelSerializer):
    label = serializers.CharField(read_only=True)
    holder = serializers.SerializerMethodField()
    unused = serializers.IntegerField(read_only=True, help_text="Tags not yet stuck on items.")

    class Meta:
        model = TagRoll
        fields = [
            "id",
            "label",
            "status",
            "size",
            "unused",
            "holder",
            "created_at",
            "received_at",
            "issued_at",
        ]
        read_only_fields = fields

    @extend_schema_field(HolderOutSerializer(allow_null=True))
    def get_holder(self, roll):
        return describe_holder(roll.rider, roll.hub)


class GenerateRollSerializer(serializers.Serializer):
    size = serializers.IntegerField(min_value=1, max_value=MAX_ROLL_SIZE)


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True)


class TagSerializer(serializers.ModelSerializer):
    """A tag looked up by code: its state and who holds its roll."""

    roll = serializers.CharField(source="roll.label", read_only=True)
    roll_status = serializers.CharField(source="roll.status", read_only=True)
    holder = serializers.SerializerMethodField()

    class Meta:
        model = Tag
        fields = ["code", "status", "roll", "roll_status", "holder"]
        read_only_fields = fields

    @extend_schema_field(HolderOutSerializer(allow_null=True))
    def get_holder(self, tag):
        return describe_holder(tag.roll.rider, tag.roll.hub)
