import pytest
from django.db import DatabaseError, connection, transaction
from django.test import RequestFactory

from apps.accounts.models import User
from apps.audit import services as audit
from apps.audit.models import AuditLog
from config.net import client_ip

pytestmark = pytest.mark.django_db


@pytest.fixture
def user():
    return User.objects.create_user("ops@example.com", "pw-123456789", name="Ops", role="admin")


def test_record_stores_actor_object_values_and_request_details(user):
    request = RequestFactory().post(
        "/", REMOTE_ADDR="10.0.0.5", HTTP_USER_AGENT="EcoMint/1.0 (Android)"
    )
    request.user = user
    entry = audit.record(
        "user.status_changed",
        user,
        request=request,
        before={"status": "active"},
        after={"status": "suspended"},
    )
    entry.refresh_from_db()
    assert entry.actor == user
    assert (entry.object_type, entry.object_id) == ("accounts.user", str(user.pk))
    assert entry.before == {"status": "active"} and entry.after == {"status": "suspended"}
    assert entry.ip == "10.0.0.5"
    assert entry.user_agent == "EcoMint/1.0 (Android)"


def test_ip_comes_from_the_proxy_header_only_behind_caddy(user, settings):
    request = RequestFactory().get("/", REMOTE_ADDR="172.18.0.2", HTTP_X_FORWARDED_FOR="41.90.1.2")
    request.user = user
    assert client_ip(request) == "172.18.0.2"  # a client could forge the header
    settings.BEHIND_PROXY = True
    assert client_ip(request) == "41.90.1.2"


def test_system_entries_have_no_actor(user):
    entry = audit.record("collection_day.closed", user)
    assert entry.actor is None and entry.ip is None


def test_model_refuses_updates_and_deletes(user):
    entry = audit.record("x", user)
    entry.action = "y"
    with pytest.raises(ValueError):
        entry.save()
    with pytest.raises(ValueError):
        entry.delete()


def test_database_refuses_updates_and_deletes_even_from_raw_sql(user):
    entry = audit.record("x", user)
    for sql in (
        "UPDATE audit_auditlog SET action = 'y' WHERE id = %s",
        "DELETE FROM audit_auditlog WHERE id = %s",
    ):
        with pytest.raises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(sql, [entry.pk])
    with pytest.raises(DatabaseError), transaction.atomic():
        AuditLog.objects.filter(pk=entry.pk).delete()
    assert AuditLog.objects.get(pk=entry.pk).action == "x"
