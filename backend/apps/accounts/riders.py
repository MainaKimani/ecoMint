"""Becoming a rider: sign-up, the application, and an Admin's decision.

    sign up ──→ account pending_approval ──→ submit application ──→ submitted
                                                    ↑                  │
                                                    └── rejected ←─────┤ (Admin)
                                                                       └──→ approved
                                                                            account active

Until approved the account can sign in but reach only the application screens (the
IsRiderApplicant permission); everything else requires an active account.
"""

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from config.api import ApiError

from .models import RiderProfile, User, normalize_email

# What a rider submits besides documents; kept in one place for create and resubmit.
APPLICATION_FIELDS = (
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
)
# Never copied into audit entries: the log would otherwise hold them unencrypted.
SECRET_FIELDS = {"national_id_number", "licence_number", "kra_pin"}


def sign_up(email: str, password: str, name: str, phone: str, request=None) -> User:
    """Creates a rider account waiting for approval. The password has already been
    checked against the password rules (RiderSignUpSerializer).

    Email and SMS verification codes arrive with Minter sign-up; until then the email
    and phone are taken as given (the Admin review sees both before approving).
    """
    email = normalize_email(email)
    try:
        with transaction.atomic():
            user = User.objects.create_user(
                email,
                password,
                name=name,
                phone=phone,
                role=User.Role.RIDER,
                status=User.Status.PENDING_APPROVAL,
            )
            audit.record("rider.signed_up", user, actor=user, request=request)
    except IntegrityError:
        raise ApiError("email_taken", "An account with this email already exists.", 409) from None
    return user


@transaction.atomic
def submit(user: User, fields: dict, request=None) -> RiderProfile:
    """Saves an application for review: the first one, or a corrected one after a
    rejection. Refused while one is under review or once approved, so a rider can't
    change details under an Admin who is checking them, and refused when another rider
    account already has this national ID number (one account per person)."""
    now = timezone.now()
    profile = RiderProfile.objects.select_for_update().filter(user=user).first()
    if profile is not None and profile.status == RiderProfile.Status.SUBMITTED:
        raise ApiError("application_under_review", "Your application is being reviewed.", 409)
    if profile is not None and profile.status == RiderProfile.Status.APPROVED:
        raise ApiError("already_approved", "Your application is already approved.", 409)

    values = {
        **{f: fields.get(f, "") for f in APPLICATION_FIELDS},
        "status": RiderProfile.Status.SUBMITTED,
        "declared_at": now,
        "submitted_at": now,
        # A resubmission starts a fresh review.
        "reviewed_by": None,
        "reviewed_at": None,
        "rejection_reason": "",
    }
    try:
        # Savepoint: a duplicate ID number is caught here, not left to break the request.
        with transaction.atomic():
            profile, created = RiderProfile.objects.update_or_create(user=user, defaults=values)
    except IntegrityError:
        # The only unique column a rider controls is the national ID hash: another
        # rider account already uses this ID number. Refused even if two submit at the
        # same moment, since the database enforces it. Which account isn't said.
        raise ApiError(
            "national_id_in_use",
            "This ID number is already registered to another rider account. "
            "Contact EcoMint if it is yours.",
            409,
        ) from None
    audit.record(
        "rider_application.submitted" if created else "rider_application.resubmitted",
        profile,
        actor=user,
        request=request,
        after={f: values[f] for f in APPLICATION_FIELDS if f not in SECRET_FIELDS},
    )
    return profile


def _for_review(user_id: int) -> RiderProfile:
    profile = (
        RiderProfile.objects.select_for_update().select_related("user").filter(pk=user_id).first()
    )
    if profile is None:
        raise ApiError("not_found", "Rider application not found.", 404)
    if profile.status != RiderProfile.Status.SUBMITTED:
        raise ApiError("not_under_review", "This application isn't waiting for review.", 409)
    return profile


@transaction.atomic
def approve(user_id: int, admin: User, request=None) -> RiderProfile:
    """Approves the application and opens the rider's account in one step. Rates,
    regions and kit are recorded separately once approved."""
    profile = _for_review(user_id)
    profile.status = RiderProfile.Status.APPROVED
    profile.reviewed_by, profile.reviewed_at = admin, timezone.now()
    profile.save(update_fields=["status", "reviewed_by", "reviewed_at"])
    rider = profile.user
    rider.status = User.Status.ACTIVE
    rider.save(update_fields=["status"])
    audit.record("rider_application.approved", profile, actor=admin, request=request)
    return profile


@transaction.atomic
def reject(user_id: int, admin: User, reason: str, request=None) -> RiderProfile:
    """Turns the application back with a reason the rider sees; the account stays
    pending so they can correct it and submit again."""
    profile = _for_review(user_id)
    profile.status = RiderProfile.Status.REJECTED
    profile.reviewed_by, profile.reviewed_at = admin, timezone.now()
    profile.rejection_reason = reason
    profile.save(update_fields=["status", "reviewed_by", "reviewed_at", "rejection_reason"])
    audit.record(
        "rider_application.rejected",
        profile,
        actor=admin,
        request=request,
        after={"reason": reason},
    )
    return profile


def record_viewed(profile: RiderProfile, admin: User, request=None) -> None:
    """Opening an application shows ID numbers and documents: who looked, and when,
    is kept for data-protection questions."""
    audit.record("rider_application.viewed", profile, actor=admin, request=request)
