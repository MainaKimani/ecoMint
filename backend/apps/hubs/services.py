"""Creating and changing hubs. Every change is audited in the same transaction."""

from django.db import transaction

from apps.audit import services as audit

from .models import Hub

FIELDS = ("name", "address", "location", "opening_hours", "capacity", "active")


def _snapshot(hub: Hub, fields=FIELDS) -> dict:
    values = {f: getattr(hub, f) for f in fields}
    if "location" in values:
        values["location"] = {"lat": hub.location.y, "lng": hub.location.x}
    return values


@transaction.atomic
def create(actor, request=None, **fields) -> Hub:
    hub = Hub.objects.create(**fields)
    audit.record("hub.created", hub, actor=actor, request=request, after=_snapshot(hub))
    return hub


@transaction.atomic
def update(hub: Hub, actor, request=None, **fields) -> Hub:
    hub = Hub.objects.select_for_update().get(pk=hub.pk)
    changed = [f for f, value in fields.items() if getattr(hub, f) != value]
    if not changed:
        return hub
    before = _snapshot(hub, changed)
    for field in changed:
        setattr(hub, field, fields[field])
    hub.save(update_fields=changed)
    audit.record(
        "hub.updated",
        hub,
        actor=actor,
        request=request,
        before=before,
        after=_snapshot(hub, changed),
    )
    return hub
