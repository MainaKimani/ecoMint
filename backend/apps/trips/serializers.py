from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.uploads.services import check_owned
from config import storage

from .models import RiderRateAgreement


class RateAgreementSerializer(serializers.ModelSerializer):
    """An agreement as Admins see it, with a 5-minute link to the signed copy."""

    created_by = serializers.CharField(source="created_by.name", read_only=True)
    signed_document_url = serializers.SerializerMethodField()

    class Meta:
        model = RiderRateAgreement
        fields = [
            "id",
            "rider",
            "base_kes",
            "per_km_kes",
            "per_pickup_kes",
            "effective_from",
            "effective_to",
            "signed_document_url",
            "created_by",
            "created_at",
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.URLField())
    def get_signed_document_url(self, agreement):
        return storage.download_url(agreement.signed_document_key)


class RateAgreementCreateSerializer(serializers.ModelSerializer):
    # Rates can't be negative; zero is allowed (e.g. no base fee).
    base_kes = serializers.DecimalField(max_digits=8, decimal_places=2, min_value=0)
    per_km_kes = serializers.DecimalField(max_digits=8, decimal_places=2, min_value=0)
    per_pickup_kes = serializers.DecimalField(max_digits=8, decimal_places=2, min_value=0)
    signed_document_key = serializers.CharField(
        help_text="From POST /uploads with purpose rate_agreement."
    )

    class Meta:
        model = RiderRateAgreement
        fields = [
            "base_kes",
            "per_km_kes",
            "per_pickup_kes",
            "effective_from",
            "signed_document_key",
        ]

    def validate_signed_document_key(self, key):
        # The uploading Admin's own file, really uploaded.
        return check_owned("rate_agreement", self.context["request"].user, key)
