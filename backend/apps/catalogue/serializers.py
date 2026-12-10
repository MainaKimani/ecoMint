from rest_framework import serializers

from .models import Brand, BulkRate, Category, ConditionGrade, DeviceModel, PriceEntry, PriceList


class CategorySerializer(serializers.ModelSerializer):
    quick_weights_g = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, max_length=6
    )

    class Meta:
        model = Category
        fields = [
            "id",
            "name",
            "kind",
            "icon",
            "has_storage",
            "weight_hint",
            "quick_weights_g",
            "position",
            "active",
        ]

    def validate(self, attrs):
        kind = attrs.get("kind", getattr(self.instance, "kind", None))
        if kind == Category.Kind.PRICED:
            for field in ("weight_hint", "quick_weights_g"):
                if attrs.get(field, getattr(self.instance, field, None)):
                    raise serializers.ValidationError({field: "Only for bulk categories."})
        if (
            self.instance is not None
            and kind != Category.Kind.PRICED
            and self.instance.models.exists()
        ):
            raise serializers.ValidationError(
                {"kind": "This category has device models, so it must stay priced."}
            )
        return attrs


class BrandSerializer(serializers.ModelSerializer):
    class Meta:
        model = Brand
        fields = ["id", "name", "active"]


class DeviceModelSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeviceModel
        fields = ["id", "brand", "category", "name", "active"]

    def validate_category(self, category):
        if category.kind != Category.Kind.PRICED:
            raise serializers.ValidationError("Device models belong to priced categories.")
        return category


class ConditionGradeSerializer(serializers.ModelSerializer):
    class Meta:
        model = ConditionGrade
        fields = ["id", "name", "description", "position", "active"]


class PriceListSerializer(serializers.ModelSerializer):
    hub_weight_tolerance_pct = serializers.DecimalField(
        max_digits=3, decimal_places=1, min_value=0, max_value=50, required=False
    )

    class Meta:
        model = PriceList
        fields = [
            "id",
            "version",
            "status",
            "published_at",
            "hub_weight_tolerance_pct",
            "min_pickup_value_kes",
        ]
        read_only_fields = ["id", "version", "status", "published_at"]


class PriceEntrySerializer(serializers.ModelSerializer):
    class Meta:
        model = PriceEntry
        fields = ["device_model", "category", "condition", "amount_kes"]
        extra_kwargs = {"device_model": {"required": False}, "category": {"required": False}}

    def validate(self, attrs):
        model, category = attrs.get("device_model"), attrs.get("category")
        if (model is None) == (category is None):
            raise serializers.ValidationError("Give either a device model or a category.")
        if category is not None and category.kind != Category.Kind.PRICED:
            raise serializers.ValidationError({"category": "Must be a priced category."})
        return attrs


class BulkRateSerializer(serializers.ModelSerializer):
    kes_per_kg = serializers.DecimalField(max_digits=8, decimal_places=2, min_value=0)

    class Meta:
        model = BulkRate
        fields = ["category", "kes_per_kg"]

    def validate_category(self, category):
        if category.kind != Category.Kind.BULK:
            raise serializers.ValidationError("Must be a bulk category.")
        return category


class PriceSheetSerializer(serializers.Serializer):
    """A price list's whole set of prices."""

    entries = PriceEntrySerializer(many=True)
    bulk_rates = BulkRateSerializer(many=True)

    def validate_entries(self, entries):
        keys = [(e.get("device_model"), e.get("category"), e["condition"]) for e in entries]
        if len(keys) != len(set(keys)):
            raise serializers.ValidationError(
                "A model or category is priced twice for a condition."
            )
        return entries

    def validate_bulk_rates(self, rates):
        if len({r["category"] for r in rates}) != len(rates):
            raise serializers.ValidationError("A category has more than one rate.")
        return rates


class PriceListDetailSerializer(PriceListSerializer):
    entries = PriceEntrySerializer(many=True, read_only=True)
    bulk_rates = BulkRateSerializer(many=True, read_only=True)

    class Meta(PriceListSerializer.Meta):
        fields = [*PriceListSerializer.Meta.fields, "entries", "bulk_rates"]


class LivePricesSerializer(serializers.Serializer):
    version = serializers.IntegerField()
    min_pickup_value_kes = serializers.IntegerField()
    entries = PriceEntrySerializer(many=True)
    bulk_rates = BulkRateSerializer(many=True)


class CatalogueSerializer(serializers.Serializer):
    """Everything a Minter can choose from and its live prices, for the app to cache and
    filter on the device. Only active entries. A device model without its own price
    takes its category's price for that condition. `prices` is null until a first
    price list is published."""

    categories = CategorySerializer(many=True)
    brands = BrandSerializer(many=True)
    models = DeviceModelSerializer(many=True)
    conditions = ConditionGradeSerializer(many=True)
    prices = LivePricesSerializer(allow_null=True)
