"""Creating and changing hubs. Every change is audited in the same transaction."""

from apps.audit import services as audit

from .models import Hub


def _describe(hub: Hub, fields) -> dict:
    values = audit.field_values(hub, fields)
    if "location" in values:
        values["location"] = {"lat": hub.location.y, "lng": hub.location.x}
    return values


def create(actor, request=None, **fields) -> Hub:
    return audit.create(
        Hub, "hub.created", actor=actor, request=request, describe=_describe, **fields
    )


def update(hub: Hub, actor, request=None, **changes) -> Hub:
    return audit.update(
        hub, changes, "hub.updated", actor=actor, request=request, describe=_describe
    )
