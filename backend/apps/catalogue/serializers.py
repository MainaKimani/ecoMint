from rest_framework import serializers

from .models import Brand, Category, ConditionGrade, DeviceModel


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


class CatalogueSerializer(serializers.Serializer):
    """Everything a Minter can choose from, for the app to cache and filter on the
    device. Only active entries; prices join this when price lists exist."""

    categories = CategorySerializer(many=True)
    brands = BrandSerializer(many=True)
    models = DeviceModelSerializer(many=True)
    conditions = ConditionGradeSerializer(many=True)
