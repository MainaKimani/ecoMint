"""Who may call an endpoint, decided on the server for every request.

Every API view declares one of these in `permission_classes`; the default (in settings)
is ActiveAccount, which lets any fully active account in and keeps pending riders out.
Role checks say who may call an endpoint at all. Which rows they may see is a separate
rule: each view's get_queryset() filters to what the caller owns (their own pickups,
their own trips, their hub's data), even when they pass the role check.

The endpoint × role matrix test (accounts/tests/test_access_matrix.py) fails when an
endpoint is added without saying who may call it.
"""

from rest_framework.permissions import BasePermission

from .claims import TWO_FACTOR_CLAIM
from .models import AdminProfile, User


def _signed_in(request) -> bool:
    return bool(request.user and request.user.is_authenticated)


def _passed_two_factor(request) -> bool:
    token = getattr(request, "auth", None)
    return bool(token is not None and hasattr(token, "get") and token.get(TWO_FACTOR_CLAIM))


class ActiveAccount(BasePermission):
    """Signed in with status `active`. Pending riders fail this check.

    Admins and Hub Leads also need a token from a two-factor sign-in. This covers a Hub
    Agent promoted to lead while holding a token from a password-only sign-in.
    """

    def has_permission(self, request, view):
        if not (_signed_in(request) and request.user.status == User.Status.ACTIVE):
            return False
        return not request.user.requires_two_factor or _passed_two_factor(request)


class _HasRole(ActiveAccount):
    role: str

    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.role == self.role


class IsMinter(_HasRole):
    role = User.Role.MINTER


class IsRider(_HasRole):
    role = User.Role.RIDER


class IsHubAgent(_HasRole):
    role = User.Role.HUB_AGENT


class IsHubLead(IsHubAgent):
    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        profile = getattr(request.user, "hub_profile", None)
        return bool(profile and profile.is_lead)


class IsRiderApplicant(BasePermission):
    """A rider whose application is pending or approved: for the application screens."""

    def has_permission(self, request, view):
        return (
            _signed_in(request)
            and request.user.role == User.Role.RIDER
            and request.user.status in (User.Status.ACTIVE, User.Status.PENDING_APPROVAL)
        )


def IsAdmin(*admin_roles: str) -> type[BasePermission]:  # noqa: N802 - reads like a class
    """Admins with one of `admin_roles`. Super admins pass every admin check.

    IsAdmin() with no roles admits any admin.
    Example: permission_classes = [IsAdmin(AdminProfile.AdminRole.FINANCE, "ops")]
    """
    allowed = set(admin_roles) | {AdminProfile.AdminRole.SUPER}

    class _IsAdmin(_HasRole):
        role = User.Role.ADMIN

        def has_permission(self, request, view):
            if not super().has_permission(request, view):
                return False
            profile = getattr(request.user, "admin_profile", None)
            return bool(profile) and (not admin_roles or profile.admin_role in allowed)

    _IsAdmin.__name__ = f"IsAdmin({', '.join(admin_roles) or 'any'})"
    return _IsAdmin
