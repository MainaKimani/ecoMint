import pytest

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
