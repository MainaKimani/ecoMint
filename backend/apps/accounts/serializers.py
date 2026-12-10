from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from . import tokens
from .models import Invite, User


class SignInSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(trim_whitespace=False)
    client = serializers.ChoiceField(choices=tokens.CLIENTS)


class RefreshSerializer(serializers.Serializer):
    # Mobile sends it here; the console's comes from the cookie instead.
    refresh = serializers.CharField(required=False)


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(trim_whitespace=False)


class TokenPairSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField(required=False, help_text="Mobile only")


class SignInResponseSerializer(serializers.Serializer):
    """Either tokens, or (Admins and Hub Leads) a challenge for the two-factor step."""

    access = serializers.CharField(required=False)
    refresh = serializers.CharField(required=False, help_text="Mobile only")
    two_factor = serializers.ChoiceField(
        choices=["verify", "setup"],
        required=False,
        help_text="Present instead of tokens: continue at two-factor/verify or /setup.",
    )
    challenge = serializers.CharField(required=False, help_text="Valid for 5 minutes")


class TwoFactorSetupConfirmResponseSerializer(TokenPairSerializer):
    recovery_codes = serializers.ListField(
        child=serializers.CharField(), help_text="Shown once; only their hashes are stored."
    )


class MeSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "email", "name", "phone", "role", "status", "phone_verified_at"]
        read_only_fields = fields


def validate_new_password(password: str, user: User, field: str = "new_password") -> None:
    """Django's password rules, reported against `field` in the API's error shape."""
    try:
        password_validation.validate_password(password, user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError({field: list(exc.messages)}) from exc


class ChallengeSerializer(serializers.Serializer):
    challenge = serializers.CharField()


class ChallengeCodeSerializer(ChallengeSerializer):
    code = serializers.CharField(max_length=32)
    client = serializers.ChoiceField(choices=tokens.CLIENTS)


class TwoFactorSetupSerializer(serializers.Serializer):
    otpauth_uri = serializers.CharField()


class InviteTokenSerializer(serializers.Serializer):
    token = serializers.CharField()


class InviteAcceptSerializer(InviteTokenSerializer):
    password = serializers.CharField(trim_whitespace=False)


class InviteSerializer(serializers.ModelSerializer):
    hub_name = serializers.CharField(source="hub.name", default=None, read_only=True)

    class Meta:
        model = Invite
        fields = [
            "id",
            "email",
            "name",
            "role",
            "admin_role",
            "hub",
            "hub_name",
            "is_lead",
            "expires_at",
        ]
        read_only_fields = fields


class InviteCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Invite
        fields = ["email", "name", "role", "admin_role", "hub", "is_lead"]
        extra_kwargs = {"admin_role": {"required": False}, "hub": {"required": False}}

    def validate(self, attrs):
        if attrs["role"] == Invite.Role.ADMIN:
            if not attrs.get("admin_role"):
                raise serializers.ValidationError({"admin_role": "Required for an admin."})
            if attrs.get("hub") or attrs.get("is_lead"):
                raise serializers.ValidationError({"hub": "Admins don't belong to a hub."})
        else:
            if not attrs.get("hub"):
                raise serializers.ValidationError({"hub": "Required for a hub agent."})
            if attrs.get("admin_role"):
                raise serializers.ValidationError({"admin_role": "Only for admins."})
        return attrs
