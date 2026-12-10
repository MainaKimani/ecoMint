"""Trips and what riders are paid for them. Trips themselves come with collection day;
for now this holds the rate agreements their fees will be worked out from."""

from django.conf import settings
from django.db import models


class RiderRateAgreement(models.Model):
    """What EcoMint pays one rider per trip, agreed in writing:

        fee = base_kes + per_km_kes × km + per_pickup_kes × collected pickups

    worked out when the hub check completes, with the agreement in force on the trip's
    collection date, rounded down to whole shillings.

    A rider's agreements follow one another without gaps or overlaps: recording a new
    one ends the current one the day before the new one starts (see trips.rates). Rates
    are never edited, so a past trip's fee can always be recomputed from what was
    agreed at the time.
    """

    rider = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="rate_agreements"
    )
    base_kes = models.DecimalField(max_digits=8, decimal_places=2)
    per_km_kes = models.DecimalField(max_digits=8, decimal_places=2)
    per_pickup_kes = models.DecimalField(max_digits=8, decimal_places=2)
    # Inclusive dates. effective_to is empty for the agreement in force until further
    # notice; it is filled when the next one is recorded.
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    # Storage key of the signed copy (apps.uploads, purpose rate_agreement).
    signed_document_key = models.CharField(max_length=200)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["rider", "-effective_from"]
        constraints = [
            # Backs up the no-overlap rule for the simplest clash: two starting together.
            models.UniqueConstraint(
                fields=["rider", "effective_from"], name="rate_agreement_one_start_per_day"
            ),
            models.CheckConstraint(
                condition=models.Q(effective_to__isnull=True)
                | models.Q(effective_to__gte=models.F("effective_from")),
                name="rate_agreement_ends_after_start",
            ),
        ]

    def __str__(self):
        return f"{self.rider} from {self.effective_from}"
