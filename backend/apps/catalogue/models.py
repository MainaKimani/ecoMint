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
