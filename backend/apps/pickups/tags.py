"""Tag rolls: generate → print → receive → issue → (return | void).

    at_printer ──receive──→ in_stock ──issue──→ issued ──return──→ in_stock
         │                     │                  │
         └────────────── void (lost or destroyed) ┘

Codes are 10 characters from Crockford's base 32 alphabet: digits and capitals without
I, L, O and U, so a code read off a smudged sticker can't be confused (0/O, 1/I/L).
That is 32^10 ≈ 10^15 possible codes; with random choice, guessing a valid one is
hopeless and the occasional collision is simply drawn again.
"""

import secrets

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.kit.holders import describe_holder
from config.api import ApiError

from .models import Tag, TagRoll

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_LENGTH = 10
MAX_ROLL_SIZE = 5000


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


def normalise(code: str) -> str:
    """What a person types or a scanner reads, made comparable: upper case, and the
    look-alike letters mapped the way Crockford's alphabet defines (O→0, I/L→1)."""
    return code.strip().upper().translate(str.maketrans("OIL", "011"))


@transaction.atomic
def generate_roll(size: int, admin, request=None) -> TagRoll:
    roll = TagRoll.objects.create(size=size, created_by=admin)
    # Draw until the roll is full; a code that already exists is skipped by the unique
    # constraint and drawn again.
    while (missing := size - roll.tags.count()) > 0:
        Tag.objects.bulk_create(
            [Tag(code=new_code(), roll=roll) for _ in range(missing)], ignore_conflicts=True
        )
    audit.record("tag_roll.generated", roll, actor=admin, request=request, after={"size": size})
    return roll


def _locked(roll: TagRoll) -> TagRoll:
    # Lock only the roll's row: Postgres can't lock the empty side of a nullable join.
    return (
        TagRoll.objects.select_for_update(of=("self",))
        .select_related("rider", "hub")
        .get(pk=roll.pk)
    )


def _require(roll: TagRoll, *statuses: str, message: str) -> None:
    if roll.status not in statuses:
        raise ApiError("roll_state", message, 409)


@transaction.atomic
def receive(roll: TagRoll, admin, request=None) -> TagRoll:
    """The printed roll came back from the printer: it can now be issued."""
    roll = _locked(roll)
    _require(roll, TagRoll.Status.AT_PRINTER, message="This roll isn't at the printer.")
    roll.status, roll.received_at = TagRoll.Status.IN_STOCK, timezone.now()
    roll.save(update_fields=["status", "received_at"])
    audit.record("tag_roll.received", roll, actor=admin, request=request)
    return roll


@transaction.atomic
def issue(roll: TagRoll, rider, hub, admin, request=None) -> TagRoll:
    roll = _locked(roll)
    _require(roll, TagRoll.Status.IN_STOCK, message="Only rolls in stock can be issued.")
    roll.status, roll.rider, roll.hub = TagRoll.Status.ISSUED, rider, hub
    roll.issued_at = timezone.now()
    roll.save(update_fields=["status", "rider", "hub", "issued_at"])
    audit.record(
        "tag_roll.issued",
        roll,
        actor=admin,
        request=request,
        after={"to": describe_holder(rider, hub)},
    )
    return roll


@transaction.atomic
def return_roll(roll: TagRoll, admin, request=None) -> TagRoll:
    """Back to stock with its remaining tags, e.g. when a rider leaves."""
    roll = _locked(roll)
    _require(roll, TagRoll.Status.ISSUED, message="This roll isn't issued to anyone.")
    holder = describe_holder(roll.rider, roll.hub)
    roll.status, roll.rider, roll.hub, roll.issued_at = TagRoll.Status.IN_STOCK, None, None, None
    roll.save(update_fields=["status", "rider", "hub", "issued_at"])
    audit.record("tag_roll.returned", roll, actor=admin, request=request, after={"from": holder})
    return roll


@transaction.atomic
def void_roll(roll: TagRoll, admin, request=None, reason: str = "") -> TagRoll:
    """A lost or destroyed roll: its unused tags can never be used, so a found sticker
    from it is rejected when scanned. Tags already on items stay attached."""
    roll = _locked(roll)
    _require(
        roll,
        TagRoll.Status.AT_PRINTER,
        TagRoll.Status.IN_STOCK,
        TagRoll.Status.ISSUED,
        message="This roll is already void.",
    )
    holder = describe_holder(roll.rider, roll.hub)
    voided = roll.tags.filter(status=Tag.Status.UNUSED).update(status=Tag.Status.VOID)
    roll.status, roll.rider, roll.hub = TagRoll.Status.VOID, None, None
    roll.save(update_fields=["status", "rider", "hub"])
    audit.record(
        "tag_roll.voided",
        roll,
        actor=admin,
        request=request,
        after={"reason": reason, "was_with": holder, "tags_voided": voided},
    )
    return roll


@transaction.atomic
def void_tag(tag: Tag, admin, request=None, reason: str = "") -> Tag:
    """One damaged or misprinted sticker."""
    tag = Tag.objects.select_for_update().get(pk=tag.pk)
    if tag.status != Tag.Status.UNUSED:
        raise ApiError(
            "tag_state", f"This tag is {tag.status}; only unused tags can be voided.", 409
        )
    tag.status = Tag.Status.VOID
    tag.save(update_fields=["status"])
    audit.record("tag.voided", tag, actor=admin, request=request, after={"reason": reason})
    return tag
