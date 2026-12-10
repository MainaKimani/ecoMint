import pytest

from apps.accounts import tokens
from apps.accounts.models import AdminProfile, HubAgentProfile, User
from apps.hubs.models import Hub


@pytest.fixture
def make_account(db):
    """Creates one account per kind of caller the permission checks tell apart."""

    def make(kind: str) -> User:
        email = f"{kind}@example.com"
        if kind == "minter":
            return User.objects.create_user(email, "pw", name=kind, role="minter")
        if kind == "rider":
            return User.objects.create_user(email, "pw", name=kind, role="rider")
        if kind == "pending_rider":
            return User.objects.create_user(
                email, "pw", name=kind, role="rider", status="pending_approval"
            )
        if kind in ("hub_agent", "hub_lead"):
            hub, _ = Hub.objects.get_or_create(
                name="Westlands", defaults={"address": "Westlands", "location": "POINT(36.8 -1.26)"}
            )
            user = User.objects.create_user(email, "pw", name=kind, role="hub_agent")
            HubAgentProfile.objects.create(user=user, hub=hub, is_lead=kind == "hub_lead")
            return user
        if kind.startswith("admin_"):
            user = User.objects.create_user(email, "pw", name=kind, role="admin")
            AdminProfile.objects.create(user=user, admin_role=kind.removeprefix("admin_"))
            return user
        raise ValueError(kind)

    return make


SIGNED_IN = (
    "minter",
    "rider",
    "pending_rider",
    "hub_agent",
    "hub_lead",
    "admin_ops",
    "admin_finance",
    "admin_super",
)


def access_token(user: User):
    """An access token as a real sign-in would issue it, with the two-factor mark for
    accounts that need it."""
    return tokens.issue(user, tokens.MOBILE, two_factor=user.requires_two_factor).access_token


def make_rider(email: str, *, approved: bool = True, national_id: str | None = None) -> User:
    """A rider with a complete application, approved (account active) or still under
    review. For tests of what happens after the application step."""
    from django.utils import timezone

    from apps.accounts.models import RiderProfile

    user = User.objects.create_user(
        email,
        "pw",
        name=email.split("@")[0].title(),
        phone="+254712345678",
        role="rider",
        status="active" if approved else "pending_approval",
    )
    now = timezone.now()
    RiderProfile.objects.create(
        user=user,
        status="approved" if approved else "submitted",
        home_area="Ruaka",
        mpesa_phone="+254712345678",
        # Unique per rider: one account per national ID.
        national_id_number=national_id or str(10_000_000 + user.pk),
        licence_number="DL1234567",
        bike_make_model="Boxer 150",
        bike_plate="KMDX 123Y",
        bike_colour_year="Red 2021",
        bike_insured_with_carrier=True,
        next_of_kin_name="Kin",
        next_of_kin_relationship="Sister",
        next_of_kin_phone="+254722000000",
        id_front_key="k",
        id_back_key="k",
        licence_key="k",
        selfie_key="k",
        declared_at=now,
        submitted_at=now,
    )
    return user
