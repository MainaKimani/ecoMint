"""What Minters can sell. Admins maintain it; nothing is deleted, only deactivated, so
past pickups keep pointing at what they were booked as. Prices live in price lists."""

from django.contrib.postgres.fields import ArrayField
from django.db import models


class Category(models.Model):
    class Kind(models.TextChoices):
        PRICED = "priced"  # fixed price by model and condition (phones, laptops)
        BULK = "bulk"  # paid by weight (chargers, microwaves)

    class Icon(models.TextChoices):
        """Which of the app's illustrations shows this category."""

        PHONE = "phone"
        LAPTOP = "laptop"
        CHARGER = "charger"
        MICROWAVE = "microwave"
        CABLE = "cable"
        APPLIANCE = "appliance"

    name = models.CharField(max_length=60, unique=True)
    kind = models.CharField(max_length=6, choices=Kind.choices)
    icon = models.CharField(max_length=10, choices=Icon.choices)
    # Storage devices can't finish hub grading until their data wipe is recorded.
    has_storage = models.BooleanField(default=False)
    # Bulk only: helps a Minter guess a weight, e.g. "A microwave is about 10–15 kg".
    weight_hint = models.CharField(max_length=160, blank=True)
    quick_weights_g = ArrayField(models.PositiveIntegerField(), default=list, blank=True)
    position = models.PositiveSmallIntegerField(default=0)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["position", "name"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name


class Brand(models.Model):
    name = models.CharField(max_length=60, unique=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class DeviceModel(models.Model):
    """A priced device, e.g. Samsung Galaxy A14 in Phones."""

    brand = models.ForeignKey(Brand, on_delete=models.PROTECT, related_name="models")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="models")
    name = models.CharField(max_length=120)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["brand__name", "name"]
        constraints = [
            models.UniqueConstraint(fields=["brand", "name"], name="device_model_unique_name")
        ]

    def __str__(self):
        return self.name


class ConditionGrade(models.Model):
    """A condition a priced device can be in, e.g. "Broken screen". Example photos come
    with file uploads."""

    name = models.CharField(max_length=60, unique=True)
    description = models.CharField(max_length=255)
    position = models.PositiveSmallIntegerField(default=0)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["position", "name"]

    def __str__(self):
        return self.name


class PriceList(models.Model):
    """A full set of prices. Admins edit one draft at a time and publish it; publishing
    retires the list that was live, so at most one is live. Published and retired lists
    never change: a booked pickup keeps the list it was booked on."""

    class Status(models.TextChoices):
        DRAFT = "draft"
        PUBLISHED = "published"
        RETIRED = "retired"

    version = models.PositiveIntegerField(unique=True)
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.DRAFT)
    published_at = models.DateTimeField(null=True, blank=True)
    # A hub weight further than this from the rider's is flagged (with a 50 g floor).
    hub_weight_tolerance_pct = models.DecimalField(max_digits=3, decimal_places=1, default=5)
    # 0 means no minimum.
    min_pickup_value_kes = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(
                fields=["status"],
                condition=models.Q(status="published"),
                name="price_list_one_published",
            ),
            models.UniqueConstraint(
                fields=["status"], condition=models.Q(status="draft"), name="price_list_one_draft"
            ),
        ]

    def __str__(self):
        return f"v{self.version} ({self.status})"


class PriceEntry(models.Model):
    """The amount for a priced item in a condition. Set for a device model, or for a
    whole category as the fallback for models without their own price."""

    price_list = models.ForeignKey(PriceList, on_delete=models.CASCADE, related_name="entries")
    device_model = models.ForeignKey(DeviceModel, on_delete=models.PROTECT, null=True, blank=True)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, null=True, blank=True)
    condition = models.ForeignKey(ConditionGrade, on_delete=models.PROTECT)
    amount_kes = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(device_model__isnull=True) ^ models.Q(category__isnull=True),
                name="price_entry_model_or_category",
            ),
            models.UniqueConstraint(
                fields=["price_list", "device_model", "condition"],
                condition=models.Q(device_model__isnull=False),
                name="price_entry_unique_model",
            ),
            models.UniqueConstraint(
                fields=["price_list", "category", "condition"],
                condition=models.Q(category__isnull=False),
                name="price_entry_unique_category",
            ),
        ]

    def __str__(self):
        return f"{self.device_model or self.category} / {self.condition}: KES {self.amount_kes}"


class BulkRate(models.Model):
    """KES per kg for a bulk category. Bulk items are paid on the rider's weight; before
    that the app shows a range from the Minter's weight guess."""

    price_list = models.ForeignKey(PriceList, on_delete=models.CASCADE, related_name="bulk_rates")
    category = models.ForeignKey(Category, on_delete=models.PROTECT)
    kes_per_kg = models.DecimalField(max_digits=8, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["price_list", "category"], name="bulk_rate_unique_category"
            )
        ]

    def __str__(self):
        return f"{self.category}: KES {self.kes_per_kg}/kg"
