"""The kit register: equipment EcoMint owns and lends to riders and hubs."""

from django.conf import settings
from django.db import models

from apps.hubs.models import Hub


class KitItem(models.Model):
    """One piece of equipment and who has it now. The history of who had it when is
    in the audit log (kit_item.issued / kit_item.returned)."""

    class Kind(models.TextChoices):
        SCALE = "scale"
        SCANNER = "scanner"
        PRINTER = "printer"

    class Status(models.TextChoices):
        IN_STOCK = "in_stock"  # at EcoMint, ready to issue
        ISSUED = "issued"  # with the rider or hub below
        IN_REPAIR = "in_repair"
        RETIRED = "retired"  # lost, broken beyond repair or sold; kept for the record

    kind = models.CharField(max_length=7, choices=Kind.choices)
    # The maker's serial number, as printed on the device.
    serial = models.CharField(max_length=60)
    # Free text for Admins, e.g. "Calibrated Dec 2026" or "cracked case".
    notes = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.IN_STOCK)
    # Set only while issued: exactly one of rider or hub.
    rider = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="kit_items",
    )
    hub = models.ForeignKey(
        Hub, on_delete=models.PROTECT, null=True, blank=True, related_name="kit_items"
    )
    issued_at = models.DateTimeField(null=True, blank=True)
    # When it last came back; kept after reissue until the next return.
    returned_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["kind", "serial"]
        constraints = [
            models.UniqueConstraint(fields=["kind", "serial"], name="kit_item_unique_serial"),
            # Issued means it has exactly one holder; anything else has none.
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
                name="kit_item_holder_matches_status",
            ),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} {self.serial}"
