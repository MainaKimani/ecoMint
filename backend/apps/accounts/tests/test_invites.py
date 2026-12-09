import re
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Invite, User
from apps.audit.models import AuditLog

from .conftest import access_token

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def celery_eager(settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True


def client_for(user):
    client = APIClient()
    client.force_authenticate(user, token=access_token(user))
    return client


@pytest.fixture
def invite(django_capture_on_commit_callbacks):
    def send(inviter, **body):
        with django_capture_on_commit_callbacks(execute=True):
            return client_for(inviter).post("/api/v1/admin/invites", body, format="json")

    return send


def token_from_email():
    return re.search(r"token=([\w-]+)", mail.outbox[-1].body).group(1)


def hub_agent_body(hub, **extra):
    return {
        "email": "Agent@Example.com",
        "name": "Agent",
        "role": "hub_agent",
        "hub": hub.pk,
        **extra,
    }


@pytest.fixture
def hub(make_account):
    return make_account("hub_agent").hub_profile.hub


def test_ops_admin_invites_a_hub_agent_who_then_signs_in(make_account, invite, hub):
    response = invite(make_account("admin_ops"), **hub_agent_body(hub))
    assert response.status_code == 201
    assert response.data["email"] == "agent@example.com"
    token = token_from_email()
    assert not Invite.objects.filter(token_hash=token).exists()  # only the hash is stored

    lookup = APIClient().post("/api/v1/auth/invites/lookup", {"token": token})
    assert lookup.data["hub_name"] == hub.name

    accept = APIClient().post(
        "/api/v1/auth/invites/accept", {"token": token, "password": "a-long-password-123"}
    )
    assert accept.status_code == 201
    user = User.objects.get(email="agent@example.com")
    assert user.role == "hub_agent" and user.hub_profile.hub == hub
    assert user.email_verified_at is not None

    sign_in = APIClient().post(
        "/api/v1/auth/sign-in",
        {"email": "agent@example.com", "password": "a-long-password-123", "client": "console"},
    )
    assert "access" in sign_in.data  # plain hub agents need no second step
    actions = set(AuditLog.objects.values_list("action", flat=True))
    assert {"invite.created", "invite.accepted", "account.created"} <= actions


def test_invited_hub_lead_goes_through_two_factor_setup(make_account, invite, hub):
    invite(make_account("admin_ops"), **hub_agent_body(hub, is_lead=True))
    APIClient().post(
        "/api/v1/auth/invites/accept", {"token": token_from_email(), "password": "a-long-pw-123"}
    )
    sign_in = APIClient().post(
        "/api/v1/auth/sign-in",
        {"email": "agent@example.com", "password": "a-long-pw-123", "client": "console"},
    )
    assert sign_in.data["two_factor"] == "setup"


def test_invite_link_works_once(make_account, invite, hub):
    invite(make_account("admin_ops"), **hub_agent_body(hub))
    body = {"token": token_from_email(), "password": "a-long-password-123"}
    assert APIClient().post("/api/v1/auth/invites/accept", body).status_code == 201
    again = APIClient().post("/api/v1/auth/invites/accept", body)
    assert again.status_code == 400 and again.data["error"]["code"] == "invite_invalid"


def test_invite_expires_after_72_hours(make_account, invite, hub):
    invite(make_account("admin_ops"), **hub_agent_body(hub))
    Invite.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    body = {"token": token_from_email(), "password": "a-long-password-123"}
    assert APIClient().post("/api/v1/auth/invites/accept", body).status_code == 400


def test_invite_lifetime_is_72_hours(make_account, invite, hub):
    invite(make_account("admin_ops"), **hub_agent_body(hub))
    created = Invite.objects.get()
    assert created.expires_at - created.created_at == timedelta(hours=72)


def test_reinviting_voids_the_earlier_link(make_account, invite, hub):
    ops = make_account("admin_ops")
    invite(ops, **hub_agent_body(hub))
    first = token_from_email()
    invite(ops, **hub_agent_body(hub))
    body = {"token": first, "password": "a-long-password-123"}
    assert APIClient().post("/api/v1/auth/invites/accept", body).status_code == 400


def test_revoked_invite_cannot_be_used(make_account, invite, hub):
    ops = make_account("admin_ops")
    created = invite(ops, **hub_agent_body(hub)).data
    assert client_for(ops).delete(f"/api/v1/admin/invites/{created['id']}").status_code == 204
    body = {"token": token_from_email(), "password": "a-long-password-123"}
    assert APIClient().post("/api/v1/auth/invites/accept", body).status_code == 400


def test_only_super_admins_invite_admins(make_account, invite):
    body = {"email": "new@example.com", "name": "New", "role": "admin", "admin_role": "finance"}
    refused = invite(make_account("admin_ops"), **body)
    assert refused.status_code == 403
    assert invite(make_account("admin_super"), **body).status_code == 201


def test_cannot_invite_an_existing_account(make_account, invite, hub):
    make_account("minter")
    response = invite(make_account("admin_ops"), **hub_agent_body(hub, email="minter@example.com"))
    assert response.status_code == 409


def test_invite_fields_must_match_the_role(make_account, invite, hub):
    super_admin = make_account("admin_super")
    no_hub = invite(super_admin, email="a@example.com", name="A", role="hub_agent")
    assert "hub" in no_hub.data["error"]["fields"]
    admin_with_hub = invite(
        super_admin, email="b@example.com", name="B", role="admin", admin_role="ops", hub=hub.pk
    )
    assert admin_with_hub.status_code == 400


def test_weak_password_is_refused_on_accept(make_account, invite, hub):
    invite(make_account("admin_ops"), **hub_agent_body(hub))
    response = APIClient().post(
        "/api/v1/auth/invites/accept", {"token": token_from_email(), "password": "12345678"}
    )
    assert response.status_code == 400
    assert not User.objects.filter(email="agent@example.com").exists()
