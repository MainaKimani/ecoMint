"""Requests and responses for rider sign-up, the application and its review."""

import re

from django.core.validators import RegexValidator
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.uploads.services import check_owned
from config import storage

from .models import RiderProfile, User, phone_validator
from .serializers import validate_new_password

# Kenyan motorbike plates: KM + two letters, three digits, a letter, e.g. "KMDX 123Y".
_PLATE = re.compile(r"^KM[A-Z]{2}\s?\d{3}[A-Z]$")


class RiderSignUpSerializer(serializers.Serializer):
    """Riders use only the app, so sign-up always issues mobile tokens."""

    email = serializers.EmailField()
    password = serializers.CharField(trim_whitespace=False)
    name = serializers.CharField(max_length=150)
    phone = serializers.CharField(validators=[phone_validator])

    def validate(self, attrs):
        # Checked against an unsaved user so "too similar to your name/email" works.
        candidate = User(email=attrs["email"], name=attrs["name"], role=User.Role.RIDER)
        validate_new_password(attrs["password"], candidate, field="password")
        return attrs


class _DocumentKeyField(serializers.CharField):
    """A storage key from POST /uploads (purpose rider_document) that must belong to
    the caller and must have been uploaded."""

    def to_internal_value(self, data):
        key = super().to_internal_value(data)
        return check_owned("rider_document", self.context["request"].user, key)


class RiderApplicationSerializer(serializers.ModelSerializer):
    """What a rider submits. The whole application is sent at once (the app keeps the
    multi-step form on the phone until the final "Submit")."""

    national_id_number = serializers.RegexField(
        r"^\d{6,9}$", error_messages={"invalid": "Enter the number on your ID, digits only."}
    )
    licence_number = serializers.RegexField(
        r"^[A-Za-z0-9]{5,20}$",
        error_messages={"invalid": "Enter the licence number, letters and digits only."},
    )
    kra_pin = serializers.CharField(
        required=False,
        allow_blank=True,
        # Case-insensitive here because field validators run before
        # validate_kra_pin, which stores it upper-case.
        validators=[
            RegexValidator(
                r"^[AP]\d{9}[A-Z]$", "A KRA PIN looks like A123456789Z.", flags=re.IGNORECASE
            )
        ],
    )
    bike_plate = serializers.CharField(max_length=12)
    id_front_key = _DocumentKeyField()
    id_back_key = _DocumentKeyField()
    licence_key = _DocumentKeyField()
    selfie_key = _DocumentKeyField()
    # The "these details and documents are mine and accurate" box must be ticked.
    declaration = serializers.BooleanField(write_only=True)

    class Meta:
        model = RiderProfile
        fields = [
            "home_area",
            "mpesa_phone",
            "national_id_number",
            "licence_number",
            "kra_pin",
            "bike_make_model",
            "bike_plate",
            "bike_colour_year",
            "bike_insured_with_carrier",
            "next_of_kin_name",
            "next_of_kin_relationship",
            "next_of_kin_phone",
            "id_front_key",
            "id_back_key",
            "licence_key",
            "selfie_key",
            "declaration",
        ]

    def validate_kra_pin(self, value):
        return value.upper()

    def validate_licence_number(self, value):
        return value.upper()

    def validate_bike_plate(self, value):
        plate = " ".join(value.upper().split())
        if not _PLATE.match(plate):
            raise serializers.ValidationError("A motorbike plate looks like KMDX 123Y.")
        # Stored one way ("KMDX 123Y") so Admins can search and compare plates.
        return f"{plate.replace(' ', '')[:4]} {plate.replace(' ', '')[4:]}"

    def validate_declaration(self, value):
        if not value:
            raise serializers.ValidationError("Confirm your details are true to apply.")
        return value


class OwnApplicationSerializer(serializers.ModelSerializer):
    """The rider's view of their own application. ID, licence and KRA numbers are not
    sent back: the phone already had them, and a stolen session shouldn't reveal them."""

    class Meta:
        model = RiderProfile
        fields = [
            "status",
            "rejection_reason",
            "submitted_at",
            "reviewed_at",
            "home_area",
            "mpesa_phone",
            "bike_make_model",
            "bike_plate",
            "bike_colour_year",
            "next_of_kin_name",
            "next_of_kin_relationship",
            "next_of_kin_phone",
        ]
        read_only_fields = fields


class ApplicationSummarySerializer(serializers.ModelSerializer):
    """One row of the Admin's application list."""

    id = serializers.IntegerField(source="user_id", read_only=True)
    name = serializers.CharField(source="user.name", read_only=True)
    email = serializers.CharField(source="user.email", read_only=True)
    phone = serializers.CharField(source="user.phone", read_only=True)

    class Meta:
        model = RiderProfile
        fields = ["id", "name", "email", "phone", "home_area", "status", "submitted_at"]
        read_only_fields = fields


class DocumentLinksSerializer(serializers.Serializer):
    """Links that open each photo for 5 minutes."""

    id_front = serializers.URLField()
    id_back = serializers.URLField()
    licence = serializers.URLField()
    selfie = serializers.URLField()


class ApplicationDetailSerializer(ApplicationSummarySerializer):
    """Everything an Admin needs to decide, including the decrypted numbers and links to
    the document photos. Opening it is audited (riders.record_viewed)."""

    documents = serializers.SerializerMethodField()
    reviewed_by = serializers.CharField(source="reviewed_by.name", default=None, read_only=True)

    class Meta(ApplicationSummarySerializer.Meta):
        fields = [
            *ApplicationSummarySerializer.Meta.fields,
            "mpesa_phone",
            "national_id_number",
            "licence_number",
            "kra_pin",
            "bike_make_model",
            "bike_plate",
            "bike_colour_year",
            "bike_insured_with_carrier",
            "next_of_kin_name",
            "next_of_kin_relationship",
            "next_of_kin_phone",
            "declared_at",
            "documents",
            "reviewed_by",
            "reviewed_at",
            "rejection_reason",
        ]
        read_only_fields = fields

    @extend_schema_field(DocumentLinksSerializer)
    def get_documents(self, profile):
        return {
            "id_front": storage.download_url(profile.id_front_key),
            "id_back": storage.download_url(profile.id_back_key),
            "licence": storage.download_url(profile.licence_key),
            "selfie": storage.download_url(profile.selfie_key),
        }


class RejectSerializer(serializers.Serializer):
    reason = serializers.CharField(
        max_length=500, help_text="Shown to the rider: say what to fix before reapplying."
    )
