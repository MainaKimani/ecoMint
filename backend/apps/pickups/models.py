"""Pickups and their items arrive with booking. For now this holds the tags riders
stick on items, so every item can be traced from doorstep to hub."""

from django.conf import settings
from django.db import models

from apps.hubs.models import Hub


class TagRoll(models.Model):
    """A printed roll of tag stickers. Codes are generated here, sent to the printer
    as a list, and the roll is "received" when the printed stickers come back. Then it
    is issued to a rider (to tag items at the doorstep) or a hub (for re-tagging).

    The holder lives on the roll: a tag is held by whoever holds its roll.
    """

    class Status(models.TextChoices):
        AT_PRINTER = "at_printer"  # codes generated, stickers not back yet
        IN_STOCK = "in_stock"
        ISSUED = "issued"
        VOID = "void"  # lost or destroyed; its unused tags are void too

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.AT_PRINTER)
    size = models.PositiveIntegerField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    received_at = models.DateTimeField(null=True, blank=True)
    # Set only while issued: exactly one of rider or hub.
    rider = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="tag_rolls",
    )
    hub = models.ForeignKey(
        Hub, on_delete=models.PROTECT, null=True, blank=True, related_name="tag_rolls"
    )
    issued_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(status="issued")
                    & (models.Q(rider__isnull=True) ^ models.Q(hub__isnull=True))
                )
                | (
                    ~models.Q(status="issued")
                    & models.Q(rider__isnull=True)
                    & models.Q(hub__isnull=True)
                ),
                name="tag_roll_holder_matches_status",
            ),
        ]

    def __str__(self):
        return self.label

    @property
    def label(self) -> str:
        """The roll's name on its box and in the app, e.g. R00042."""
        return f"R{self.pk:05d}"


class Tag(models.Model):
    """One sticker. Its code is random, so codes can't be guessed or forged in sequence;
    a code the system didn't generate is rejected when scanned."""

    class Status(models.TextChoices):
        UNUSED = "unused"  # on its roll; usable once the roll is issued
        ATTACHED = "attached"  # stuck on a pickup item (set at collection)
        VOID = "void"  # damaged, lost with its roll, or otherwise never to be used

    code = models.CharField(max_length=10, unique=True)
    roll = models.ForeignKey(TagRoll, on_delete=models.PROTECT, related_name="tags")
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.UNUSED)
    # The pickup item it is attached to joins this when pickups exist.

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return self.code
