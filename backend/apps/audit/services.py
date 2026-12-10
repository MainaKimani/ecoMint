"""Writing audit entries. Call record() inside the same transaction as the change it
describes, so the entry and the change are saved together or not at all."""

import json
from typing import Any

from django.core.serializers.json import DjangoJSONEncoder
from django.db import models, transaction

from config.net import client_ip

from .models import AuditLog


def _json_safe(values: dict[str, Any] | None) -> dict[str, Any] | None:
    if values is None:
        return None
    return json.loads(json.dumps(values, cls=DjangoJSONEncoder))


def record(
    action: str,
    obj: models.Model,
    *,
    actor=None,
    request=None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> AuditLog:
    if actor is None and request is not None and request.user.is_authenticated:
        actor = request.user
    return AuditLog.objects.create(
        actor=actor,
        action=action,
        object_type=obj._meta.label_lower,
        object_id=str(obj.pk),
        before=_json_safe(before),
        after=_json_safe(after),
        ip=client_ip(request),
        user_agent=(request.META.get("HTTP_USER_AGENT", "")[:255] if request else ""),
    )


def field_values(obj: models.Model, fields) -> dict[str, Any]:
    """Stored values of `fields` for an audit entry: foreign keys as ids."""
    return {f: obj._meta.get_field(f).value_from_object(obj) for f in fields}


@transaction.atomic
def create(model, action: str, *, actor=None, request=None, describe=field_values, **fields):
    """Creates a row and audits it as `action` with all its stored values, together or
    not at all."""
    obj = model._default_manager.create(**fields)
    stored = [f.name for f in model._meta.concrete_fields if not f.primary_key]
    record(action, obj, actor=actor, request=request, after=describe(obj, stored))
    return obj


@transaction.atomic
def update(obj, changes: dict, action: str, *, actor=None, request=None, describe=field_values):
    """Applies `changes` under a row lock and audits only the fields whose value
    actually changed. No change, no save and no entry. Returns the fresh row."""
    obj = type(obj)._default_manager.select_for_update().get(pk=obj.pk)
    changed = [f for f, value in changes.items() if getattr(obj, f) != value]
    if not changed:
        return obj
    before = describe(obj, changed)
    for field in changed:
        setattr(obj, field, changes[field])
    obj.save(update_fields=changed)
    record(action, obj, actor=actor, request=request, before=before, after=describe(obj, changed))
    return obj
