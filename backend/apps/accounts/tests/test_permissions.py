import pytest
from rest_framework.test import APIRequestFactory

from apps.accounts import permissions as p
from apps.accounts.models import AdminProfile

from .conftest import SIGNED_IN, access_token

pytestmark = pytest.mark.django_db

CHECKS = {
    "ActiveAccount": (p.ActiveAccount, set(SIGNED_IN) - {"pending_rider"}),
    "IsMinter": (p.IsMinter, {"minter"}),
    "IsRider": (p.IsRider, {"rider"}),
    "IsRiderApplicant": (p.IsRiderApplicant, {"rider", "pending_rider"}),
    "IsHubAgent": (p.IsHubAgent, {"hub_agent", "hub_lead"}),
    "IsHubLead": (p.IsHubLead, {"hub_lead"}),
    "IsAdmin()": (p.IsAdmin(), {"admin_ops", "admin_finance", "admin_super"}),
    "IsAdmin(finance)": (
        p.IsAdmin(AdminProfile.AdminRole.FINANCE),
        {"admin_finance", "admin_super"},
    ),
    "IsAdmin(super)": (p.IsAdmin(AdminProfile.AdminRole.SUPER), {"admin_super"}),
}


def allowed(check, user, *, two_factor_token=True) -> bool:
    request = APIRequestFactory().get("/")
    request.user = user
    request.auth = access_token(user) if two_factor_token and user.is_authenticated else None
    return check().has_permission(request, view=None)


@pytest.mark.parametrize("name", CHECKS)
def test_each_check_admits_exactly_the_expected_callers(name, make_account):
    check, expected = CHECKS[name]
    admitted = {kind for kind in SIGNED_IN if allowed(check, make_account(kind))}
    assert admitted == expected


@pytest.mark.parametrize("name", CHECKS)
def test_no_check_admits_anonymous_callers(name):
    from django.contrib.auth.models import AnonymousUser

    assert not allowed(CHECKS[name][0], AnonymousUser())


def test_suspended_accounts_fail_every_check(make_account):
    user = make_account("admin_super")
    user.status = "suspended"
    assert not any(allowed(check, user) for check, _ in CHECKS.values())


@pytest.mark.parametrize("kind", ["admin_super", "admin_ops", "hub_lead"])
def test_admins_and_hub_leads_need_a_two_factor_token(kind, make_account):
    from apps.accounts import tokens

    user = make_account(kind)
    request = APIRequestFactory().get("/")
    request.user = user
    request.auth = tokens.issue(user, tokens.MOBILE).access_token  # password-only sign-in
    assert not p.ActiveAccount().has_permission(request, view=None)


def test_plain_hub_agents_and_minters_need_no_two_factor_token(make_account):
    for kind in ("hub_agent", "minter"):
        assert allowed(p.ActiveAccount, make_account(kind), two_factor_token=False)
