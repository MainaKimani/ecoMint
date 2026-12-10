from rest_framework import serializers

from .services import CONTENT_TYPES, PURPOSES


class UploadRequestSerializer(serializers.Serializer):
    purpose = serializers.ChoiceField(choices=sorted(PURPOSES))
    content_type = serializers.ChoiceField(choices=sorted(CONTENT_TYPES))


class UploadFormSerializer(serializers.Serializer):
    """Where and how to upload. POST multipart to `url` with every entry of `fields`
    plus the file as `file`, within `expires_in` seconds. Then send `key` with the
    request that uses the file."""

    key = serializers.CharField()
    url = serializers.URLField()
    fields = serializers.DictField(child=serializers.CharField())
    expires_in = serializers.IntegerField()
