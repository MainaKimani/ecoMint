"""Every API endpoint × every kind of caller.

ACCESS lists who may call each endpoint. A new endpoint that isn't listed here fails
test_every_endpoint_is_listed, so access is always a deliberate decision with a test.
"Allowed" means the permission check passes (any status but 401/403: the request
itself may still be invalid). "Refused" means 401 or 403.
"""

import re

import pytest
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.test import APIClient

from .conftest import SIGNED_IN, access_token

pytestmark = pytest.mark.django_db

PUBLIC = "public"
EVERYONE_SIGNED_IN = frozenset(SIGNED_IN)
ACTIVE_ACCOUNTS = EVERYONE_SIGNED_IN - {"pending_rider"}

ACCESS = {
    ("POST", "/api/v1/auth/sign-in"): PUBLIC,
    ("POST", "/api/v1/auth/refresh"): PUBLIC,
    ("POST", "/api/v1/auth/logout"): PUBLIC,
    ("POST", "/api/v1/auth/password-reset"): PUBLIC,
    ("POST", "/api/v1/auth/password-reset/confirm"): PUBLIC,
    ("POST", "/api/v1/auth/two-factor/setup"): PUBLIC,
    ("POST", "/api/v1/auth/two-factor/setup/confirm"): PUBLIC,
    ("POST", "/api/v1/auth/two-factor/verify"): PUBLIC,
    ("POST", "/api/v1/auth/invites/lookup"): PUBLIC,
    ("POST", "/api/v1/auth/invites/accept"): PUBLIC,
    ("POST", "/api/v1/auth/rider-sign-up"): PUBLIC,
    ("GET", "/api/v1/me"): EVERYONE_SIGNED_IN,
    ("GET", "/api/v1/rider/application"): frozenset({"rider", "pending_rider"}),
    ("PUT", "/api/v1/rider/application"): frozenset({"rider", "pending_rider"}),
    ("GET", "/api/v1/admin/rider-applications"): frozenset({"admin_ops", "admin_super"}),
    ("GET", "/api/v1/admin/rider-applications/<pk>"): frozenset({"admin_ops", "admin_super"}),
    ("POST", "/api/v1/admin/rider-applications/<pk>/approve"): frozenset(
        {"admin_ops", "admin_super"}
    ),
    ("POST", "/api/v1/admin/rider-applications/<pk>/reject"): frozenset(
        {"admin_ops", "admin_super"}
    ),
    # Ops and Super; inviting an Admin is further limited to Super (tested in test_invites).
    ("POST", "/api/v1/admin/invites"): frozenset({"admin_ops", "admin_super"}),
    ("DELETE", "/api/v1/admin/invites/<invite_id>"): frozenset({"admin_ops", "admin_super"}),
    ("GET", "/api/v1/admin/hubs"): frozenset({"admin_ops", "admin_super"}),
    ("POST", "/api/v1/admin/hubs"): frozenset({"admin_ops", "admin_super"}),
    ("GET", "/api/v1/admin/hubs/<hub_id>"): frozenset({"admin_ops", "admin_super"}),
    ("PATCH", "/api/v1/admin/hubs/<hub_id>"): frozenset({"admin_ops", "admin_super"}),
    ("GET", "/api/v1/catalogue"): ACTIVE_ACCOUNTS,
    **{
        (method, f"/api/v1/admin/catalogue/{kind}{suffix}"): frozenset({"admin_ops", "admin_super"})
        for kind in ("categories", "brands", "models", "conditions")
        for method, suffix in (("GET", ""), ("POST", ""), ("GET", "/<pk>"), ("PATCH", "/<pk>"))
    },
    # Further limited by purpose (tested in uploads/tests).
    ("POST", "/api/v1/uploads"): frozenset({"rider", "pending_rider", "admin_ops", "admin_super"}),
    ("GET", "/api/v1/regions/lookup"): ACTIVE_ACCOUNTS,
    ("POST", "/api/v1/regions/interest"): ACTIVE_ACCOUNTS,
    ("GET", "/api/v1/admin/regions"): frozenset({"admin_ops", "admin_super"}),
    ("POST", "/api/v1/admin/regions"): frozenset({"admin_ops", "admin_super"}),
    ("GET", "/api/v1/admin/regions/<pk>"): frozenset({"admin_ops", "admin_super"}),
    ("PATCH", "/api/v1/admin/regions/<pk>"): frozenset({"admin_ops", "admin_super"}),
    ("GET", "/api/v1/admin/regions/<pk>/schedules"): frozenset({"admin_ops", "admin_super"}),
    ("POST", "/api/v1/admin/regions/<pk>/schedules"): frozenset({"admin_ops", "admin_super"}),
    ("PATCH", "/api/v1/admin/schedules/<pk>"): frozenset({"admin_ops", "admin_super"}),
    ("GET", "/api/v1/admin/regions/<pk>/collection-days"): frozenset({"admin_ops", "admin_super"}),
    ("POST", "/api/v1/admin/regions/<pk>/collection-days"): frozenset({"admin_ops", "admin_super"}),
    ("PATCH", "/api/v1/admin/collection-days/<pk>"): frozenset({"admin_ops", "admin_super"}),
    ("GET", "/api/v1/admin/regions/<pk>/riders"): frozenset({"admin_ops", "admin_super"}),
    ("POST", "/api/v1/admin/regions/<pk>/riders"): frozenset({"admin_ops", "admin_super"}),
    ("PATCH", "/api/v1/admin/regions/<pk>/riders/<rider_id>"): frozenset(
        {"admin_ops", "admin_super"}
    ),
    ("DELETE", "/api/v1/admin/regions/<pk>/riders/<rider_id>"): frozenset(
        {"admin_ops", "admin_super"}
    ),
    ("GET", "/api/v1/admin/riders/<rider_id>/rate-agreements"): frozenset(
        {"admin_ops", "admin_super"}
    ),
    ("POST", "/api/v1/admin/riders/<rider_id>/rate-agreements"): frozenset(
        {"admin_ops", "admin_super"}
    ),
    **{
        key: frozenset({"admin_ops", "admin_super"})
        for key in (
            ("GET", "/api/v1/admin/kit"),
            ("POST", "/api/v1/admin/kit"),
            ("GET", "/api/v1/admin/kit/<pk>"),
            ("PATCH", "/api/v1/admin/kit/<pk>"),
            ("POST", "/api/v1/admin/kit/<pk>/issue"),
            ("POST", "/api/v1/admin/kit/<pk>/return"),
            ("GET", "/api/v1/admin/tag-rolls"),
            ("POST", "/api/v1/admin/tag-rolls"),
            ("GET", "/api/v1/admin/tag-rolls/<pk>"),
            ("GET", "/api/v1/admin/tag-rolls/<pk>/codes"),
            ("POST", "/api/v1/admin/tag-rolls/<pk>/receive"),
            ("POST", "/api/v1/admin/tag-rolls/<pk>/issue"),
            ("POST", "/api/v1/admin/tag-rolls/<pk>/return"),
            ("POST", "/api/v1/admin/tag-rolls/<pk>/void"),
            ("GET", "/api/v1/admin/tags/<code>"),
            ("POST", "/api/v1/admin/tags/<code>/void"),
        )
    },
    ("GET", "/api/v1/admin/rate-agreements/<pk>"): frozenset({"admin_ops", "admin_super"}),
    ("DELETE", "/api/v1/admin/rate-agreements/<pk>"): frozenset({"admin_ops", "admin_super"}),
    **{
        (method, f"/api/v1/admin/price-lists{suffix}"): frozenset({"admin_ops", "admin_super"})
        for method, suffix in (
            ("GET", ""),
            ("POST", ""),
            ("GET", "/<pk>"),
            ("PATCH", "/<pk>"),
            ("DELETE", "/<pk>"),
            ("PUT", "/<pk>/prices"),
            ("POST", "/<pk>/publish"),
        )
    },
}

METHODS = ("get", "post", "put", "patch", "delete")


def _api_endpoints():
    """(METHOD, path) for every API view, with URL parameters shown as <name>."""
    found = set()

    def walk(patterns, prefix):
        for pattern in patterns:
            route = prefix + str(pattern.pattern)
            if isinstance(pattern, URLResolver):
                walk(pattern.url_patterns, route)
            elif isinstance(pattern, URLPattern) and route.startswith("api/"):
                view_class = getattr(pattern.callback, "view_class", None)
                route = re.sub(r"<(?:\w+:)?(\w+)>", r"<\1>", route)
                for method in METHODS:
                    if view_class is not None and hasattr(view_class, method):
                        found.add((method.upper(), "/" + route))

    walk(get_resolver().url_patterns, "")
    return found


def test_every_endpoint_is_listed():
    endpoints = _api_endpoints()
    assert endpoints - ACCESS.keys() == set(), "add these endpoints to ACCESS"
    assert ACCESS.keys() - endpoints == set(), "these ACCESS entries no longer exist"


def _call(client, method, path):
    path = re.sub(r"<\w+>", "1", path)  # any id: allowed callers may then get 404
    return getattr(client, method.lower())(path, {}, format="json")


@pytest.mark.parametrize("method,path", sorted(k for k, v in ACCESS.items() if v != PUBLIC))
def test_anonymous_callers_are_refused(method, path):
    assert _call(APIClient(), method, path).status_code == 401


@pytest.mark.parametrize("kind", SIGNED_IN)
@pytest.mark.parametrize("method,path", sorted(k for k, v in ACCESS.items() if v != PUBLIC))
def test_each_caller_is_allowed_or_refused_as_listed(method, path, kind, make_account):
    user = make_account(kind)
    client = APIClient()
    client.force_authenticate(user, token=access_token(user))
    status = _call(client, method, path).status_code
    if kind in ACCESS[(method, path)]:
        assert status not in (401, 403), f"{kind} should reach {method} {path}"
    else:
        assert status in (401, 403), f"{kind} must not reach {method} {path}"
