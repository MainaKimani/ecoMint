from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from config.encryption import EncryptedTextField, blind_index

# E.164, e.g. +254712345678. Phones are not unique: a household may share one.
phone_validator = RegexValidator(
    r"^\+[1-9]\d{7,14}$", "Enter the phone number in international form, e.g. +254712345678."
)


def normalize_email(email: str) -> str:
    """Emails are compared case-insensitively, so they are stored lower-cased."""
    return email.strip().lower()


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **fields):
        if not email:
            raise ValueError("Email is required")
        user = self.model(email=normalize_email(email), **fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **fields):
        # Developer access to Django admin only; app permissions come from role.
        fields.setdefault("role", User.Role.ADMIN)
        fields.update(is_staff=True, is_superuser=True)
        user = self.create_user(email, password, **fields)
        AdminProfile.objects.create(user=user, admin_role=AdminProfile.AdminRole.SUPER)
        return user

    def get_by_natural_key(self, email):
        return self.get(email=normalize_email(email))


class User(AbstractBaseUser, PermissionsMixin):
    class Role(models.TextChoices):
        MINTER = "minter"
        RIDER = "rider"
        HUB_AGENT = "hub_agent"
        ADMIN = "admin"

    class Status(models.TextChoices):
        ACTIVE = "active"
        PENDING_APPROVAL = "pending_approval"
        SUSPENDED = "suspended"
        DELETED = "deleted"

    email = models.EmailField(unique=True)
    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=16, blank=True, validators=[phone_validator])
    phone_verified_at = models.DateTimeField(null=True, blank=True)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    # One role per account; it cannot change after creation (see save()).
    role = models.CharField(max_length=16, choices=Role.choices)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.ACTIVE)
    is_staff = models.BooleanField(default=False)  # Django admin access, developers only
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["name"]

    class Meta:
        constraints = [
            # Backs up normalize_email(): two spellings of one address can never both exist.
            models.CheckConstraint(
                condition=models.Q(email=Lower("email")), name="user_email_lowercase"
            ),
        ]
        indexes = [models.Index(fields=["phone"])]

    def __str__(self):
        return self.email

    @property
    def is_active(self):
        # Pending riders can sign in, but only reach their application screens.
        return self.status in (self.Status.ACTIVE, self.Status.PENDING_APPROVAL)

    @property
    def requires_two_factor(self):
        if self.role == self.Role.ADMIN:
            return True
        profile = getattr(self, "hub_profile", None) if self.role == self.Role.HUB_AGENT else None
        return bool(profile and profile.is_lead)

    def save(self, *args, **kwargs):
        self.email = normalize_email(self.email)
        if self.pk:
            stored_role = type(self).objects.filter(pk=self.pk).values_list("role", flat=True)
            if stored_role and stored_role[0] != self.role:
                raise ValueError("An account's role cannot change")
        super().save(*args, **kwargs)


class AdminProfile(models.Model):
    class AdminRole(models.TextChoices):
        OPS = "ops"
        FINANCE = "finance"
        SUPER = "super"

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="admin_profile")
    admin_role = models.CharField(max_length=8, choices=AdminRole.choices)

    def __str__(self):
        return f"{self.user} ({self.admin_role})"


class HubAgentProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="hub_profile")
    hub = models.ForeignKey("hubs.Hub", on_delete=models.PROTECT, related_name="agents")
    is_lead = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.user} @ {self.hub}"


class Invite(models.Model):
    """A one-time link that lets a Hub Agent or Admin set up their account.

    Only a SHA-256 hash of the link's token is stored; the token itself is only in the email.
    """

    class Role(models.TextChoices):
        HUB_AGENT = "hub_agent"
        ADMIN = "admin"

    email = models.EmailField()
    name = models.CharField(max_length=150)
    role = models.CharField(max_length=16, choices=Role.choices)
    admin_role = models.CharField(max_length=8, choices=AdminProfile.AdminRole.choices, blank=True)
    hub = models.ForeignKey("hubs.Hub", on_delete=models.PROTECT, null=True, blank=True)
    is_lead = models.BooleanField(default=False)
    token_hash = models.CharField(max_length=64, unique=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(role="admin", hub__isnull=True, is_lead=False)
                    & ~models.Q(admin_role="")
                )
                | models.Q(role="hub_agent", hub__isnull=False, admin_role=""),
                name="invite_role_fields_match",
            ),
        ]

    def __str__(self):
        return f"Invite {self.email} ({self.role})"

    @property
    def is_open(self):
        return (
            self.accepted_at is None
            and self.revoked_at is None
            and self.expires_at > timezone.now()
        )


class RecoveryCode(models.Model):
    """One-time codes for signing in when the authenticator phone is lost. Stored hashed."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="recovery_codes")
    code_hash = models.CharField(max_length=64)
    used_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Recovery code for {self.user}"


class RiderProfile(models.Model):
    """A rider's application and the details EcoMint keeps about them.

    The account exists from sign-up (status pending_approval); this row exists from the
    first submitted application. Approving it makes the account active. Its primary
    key is the user's id, so "rider 12" means the same thing everywhere.

    National ID, licence and KRA PIN numbers are encrypted in the database (see
    config/encryption.py). Document photos live in private storage, opened only through
    5-minute links that Admins request.
    """

    class Status(models.TextChoices):
        SUBMITTED = "submitted"  # waiting for an Admin
        APPROVED = "approved"
        REJECTED = "rejected"  # the rider may correct it and submit again

    user = models.OneToOneField(
        User, on_delete=models.CASCADE, primary_key=True, related_name="rider_profile"
    )
    status = models.CharField(max_length=9, choices=Status.choices)

    # Where they live, as they describe it; Admins assign actual regions after approval.
    home_area = models.CharField(max_length=80)
    # Trip pay goes here. Often the account phone, but not necessarily.
    mpesa_phone = models.CharField(max_length=16, validators=[phone_validator])
    national_id_number = EncryptedTextField()
    # Keyed hash of the ID number: one rider account per national ID, and how Admins
    # search by ID number. Kept in step by save().
    national_id_hash = models.CharField(max_length=64, unique=True, editable=False)
    licence_number = EncryptedTextField()
    kra_pin = EncryptedTextField(blank=True)  # optional at first

    bike_make_model = models.CharField(max_length=80)
    bike_plate = models.CharField(max_length=12)
    bike_colour_year = models.CharField(max_length=40)
    # The rider's own declaration; checked at the in-person induction.
    bike_insured_with_carrier = models.BooleanField()

    next_of_kin_name = models.CharField(max_length=150)
    next_of_kin_relationship = models.CharField(max_length=40)
    next_of_kin_phone = models.CharField(max_length=16, validators=[phone_validator])

    # Storage keys of the uploaded photos (apps.uploads, purpose rider_document).
    id_front_key = models.CharField(max_length=200)
    id_back_key = models.CharField(max_length=200)
    licence_key = models.CharField(max_length=200)
    selfie_key = models.CharField(max_length=200)

    # When they confirmed "these details and documents are mine and accurate".
    declared_at = models.DateTimeField()
    submitted_at = models.DateTimeField()
    reviewed_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    # Shown to the rider, so written for them: what to fix before submitting again.
    rejection_reason = models.TextField(blank=True)

    def __str__(self):
        return f"Rider {self.user} ({self.status})"

    def save(self, *args, **kwargs):
        self.national_id_hash = blind_index(self.national_id_number)
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = {*kwargs["update_fields"], "national_id_hash"}
        super().save(*args, **kwargs)
