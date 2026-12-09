from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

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
