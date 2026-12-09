"""Inviting Hub Agents and Admins. They can't sign up themselves: an Admin invites them,
and the emailed one-time link (72 hours) lets them choose a password."""

import hashlib
import secrets

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from config.api import ApiError

from .models import AdminProfile, HubAgentProfile, Invite, User, normalize_email


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def can_invite(inviter: User, role: str) -> bool:
    profile = getattr(inviter, "admin_profile", None)
    if profile is None:
        return False
    if role == Invite.Role.ADMIN:
        return profile.admin_role == AdminProfile.AdminRole.SUPER  # managing admins is Super only
    return profile.admin_role in (AdminProfile.AdminRole.OPS, AdminProfile.AdminRole.SUPER)


@transaction.atomic
def create(inviter: User, request=None, **fields) -> tuple[Invite, str]:
    """Returns the invite and the raw token for the email. Re-inviting an email voids
    its earlier open invite."""
    if not can_invite(inviter, fields["role"]):
        raise ApiError("permission_denied", "You can't invite this kind of account.", 403)
    email = normalize_email(fields.pop("email"))
    if User.objects.filter(email=email).exists():
        raise ApiError("email_taken", "An account with this email already exists.", 409)
    Invite.objects.filter(email=email, accepted_at__isnull=True, revoked_at__isnull=True).update(
        revoked_at=timezone.now()
    )

    token = secrets.token_urlsafe(32)
    now = timezone.now()
    invite = Invite.objects.create(
        email=email,
        token_hash=_hash(token),
        created_by=inviter,
        created_at=now,
        expires_at=now + settings.INVITE_LIFETIME,
        **fields,
    )
    audit.record(
        "invite.created",
        invite,
        actor=inviter,
        request=request,
        after={
            "email": email,
            **{k: getattr(invite, k) for k in ("role", "admin_role", "is_lead")},
            "hub": invite.hub_id,
        },
    )
    return invite, token


def find_open(token: str) -> Invite:
    invite = Invite.objects.select_related("hub").filter(token_hash=_hash(token)).first()
    if invite is None or not invite.is_open:
        raise ApiError("invite_invalid", "This invite has expired or was already used.", 400)
    return invite


@transaction.atomic
def revoke(invite: Invite, actor: User, request=None) -> None:
    if not can_invite(actor, invite.role):
        raise ApiError("permission_denied", "You can't revoke this invite.", 403)
    if invite.accepted_at is None and invite.revoked_at is None:
        invite.revoked_at = timezone.now()
        invite.save(update_fields=["revoked_at"])
        audit.record("invite.revoked", invite, actor=actor, request=request)


def accept(token: str, password: str, request=None) -> User:
    with transaction.atomic():
        invite = Invite.objects.select_for_update().filter(token_hash=_hash(token)).first()
        if invite is None or not invite.is_open:
            raise ApiError("invite_invalid", "This invite has expired or was already used.", 400)
        try:
            with transaction.atomic():
                user = User(email=invite.email, name=invite.name, role=invite.role)
                user.email_verified_at = timezone.now()  # they received the link
                user.set_password(password)
                user.save()
        except IntegrityError as exc:
            raise ApiError(
                "email_taken", "An account with this email already exists.", 409
            ) from exc
        if invite.role == Invite.Role.ADMIN:
            AdminProfile.objects.create(user=user, admin_role=invite.admin_role)
        else:
            HubAgentProfile.objects.create(user=user, hub=invite.hub, is_lead=invite.is_lead)
        invite.accepted_at = timezone.now()
        invite.save(update_fields=["accepted_at"])
        audit.record("invite.accepted", invite, actor=user, request=request)
        audit.record(
            "account.created",
            user,
            actor=user,
            request=request,
            after={"email": user.email, "role": user.role},
        )
    return user
