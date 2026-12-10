"""Which uploads exist and who may make them.

An upload's key encodes its purpose and its owner: `<prefix>/<user id>/<random>.<ext>`.
That is how a later request proves a file is the caller's own: the key must start with
the caller's prefix and the file must really be in storage. No table of uploads is
needed, and a client can't attach someone else's file by guessing a key.
"""

import uuid
from dataclasses import dataclass

from rest_framework import serializers
from rest_framework.permissions import BasePermission

from apps.accounts.models import AdminProfile
from apps.accounts.permissions import IsAdmin, IsRiderApplicant
from config import storage

# What clients may upload. Photos only: the app takes pictures of documents too.
CONTENT_TYPES = {"image/jpeg": "jpg", "image/png": "png"}


@dataclass(frozen=True)
class Purpose:
    prefix: str
    # Who may upload for this purpose: a DRF permission class.
    permission: type[BasePermission]


# Item photos join this when booking is built.
PURPOSES = {
    # A rider's ID, licence and selfie photos, sent with the application.
    "rider_document": Purpose(prefix="rider-documents", permission=IsRiderApplicant),
    # The signed copy of a rider's rate agreement, scanned by the Admin recording it.
    "rate_agreement": Purpose(
        prefix="rate-agreements", permission=IsAdmin(AdminProfile.AdminRole.OPS)
    ),
}


def may_upload(purpose: str, request, view) -> bool:
    return PURPOSES[purpose].permission().has_permission(request, view)


def new_key(purpose: str, user, content_type: str) -> str:
    return f"{PURPOSES[purpose].prefix}/{user.pk}/{uuid.uuid4().hex}.{CONTENT_TYPES[content_type]}"


def check_owned(purpose: str, user, key: str) -> str:
    """Validates a key a client submits: it must be one of the caller's own uploads
    for this purpose, and the file must be in storage. Raises a validation error
    otherwise, so it can be called from a serializer."""
    if not key.startswith(f"{PURPOSES[purpose].prefix}/{user.pk}/"):
        raise serializers.ValidationError("Not one of your uploads.")
    if not storage.exists(key):
        raise serializers.ValidationError("The file hasn't been uploaded.")
    return key
