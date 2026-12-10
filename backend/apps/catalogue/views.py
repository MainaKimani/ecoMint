from django.db.models import Q
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.generics import GenericAPIView
from rest_framework.mixins import ListModelMixin
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import AdminProfile
from apps.accounts.permissions import IsAdmin
from apps.audit import services as audit
from config.api import ApiError

from . import pricing
from . import serializers as s
from .models import Brand, Category, ConditionGrade, DeviceModel, PriceList

# Pricing and the catalogue are an operations job (PRD 6.4): Ops and Super admins.
ManagesCatalogue = IsAdmin(AdminProfile.AdminRole.OPS)


class CatalogueView(APIView):
    """Any active account: Minters to book, Riders at the doorstep, Hub Agents to grade."""

    @extend_schema(responses=s.CatalogueSerializer)
    def get(self, request):
        models = DeviceModel.objects.filter(active=True, brand__active=True, category__active=True)
        live = pricing.live()
        prices = None
        if live is not None:
            prices = {
                "version": live.version,
                "min_pickup_value_kes": live.min_pickup_value_kes,
                "entries": live.entries.filter(condition__active=True).filter(
                    Q(device_model__in=models) | Q(category__active=True)
                ),
                "bulk_rates": live.bulk_rates.filter(category__active=True),
            }
        catalogue = {
            "categories": Category.objects.filter(active=True),
            "brands": Brand.objects.filter(active=True),
            "models": models,
            "conditions": ConditionGrade.objects.filter(active=True),
            "prices": prices,
        }
        return Response(s.CatalogueSerializer(catalogue).data)


class _AdminList(ListModelMixin, GenericAPIView):
    """List every entry, inactive ones included, and add new ones."""

    permission_classes = [ManagesCatalogue]
    pagination_class = None

    def get_queryset(self):
        return self.serializer_class.Meta.model.objects.all()

    def get(self, request):
        return self.list(request)

    def post(self, request):
        data = self.get_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        model = self.serializer_class.Meta.model
        obj = audit.create(
            model,
            f"{model._meta.model_name}.created",
            actor=request.user,
            request=request,
            **data.validated_data,
        )
        return Response(self.get_serializer(obj).data, status=status.HTTP_201_CREATED)


class _AdminDetail(GenericAPIView):
    """Read and edit one entry. Nothing is deleted: set `active` to false instead."""

    permission_classes = [ManagesCatalogue]
    lookup_url_kwarg = "pk"

    def get_queryset(self):
        return self.serializer_class.Meta.model.objects.all()

    def get(self, request, pk: int):
        return Response(self.get_serializer(self.get_object()).data)

    def patch(self, request, pk: int):
        obj = self.get_object()
        data = self.get_serializer(obj, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        obj = audit.update(
            obj,
            data.validated_data,
            f"{obj._meta.model_name}.updated",
            actor=request.user,
            request=request,
        )
        return Response(self.get_serializer(obj).data)


class AdminCategoryList(_AdminList):
    serializer_class = s.CategorySerializer


class AdminCategoryDetail(_AdminDetail):
    serializer_class = s.CategorySerializer


class AdminBrandList(_AdminList):
    serializer_class = s.BrandSerializer


class AdminBrandDetail(_AdminDetail):
    serializer_class = s.BrandSerializer


class AdminDeviceModelList(_AdminList):
    serializer_class = s.DeviceModelSerializer


class AdminDeviceModelDetail(_AdminDetail):
    serializer_class = s.DeviceModelSerializer


class AdminConditionList(_AdminList):
    serializer_class = s.ConditionGradeSerializer


class AdminConditionDetail(_AdminDetail):
    serializer_class = s.ConditionGradeSerializer


class AdminPriceListList(APIView):
    permission_classes = [ManagesCatalogue]

    @extend_schema(responses=s.PriceListSerializer(many=True))
    def get(self, request):
        return Response(s.PriceListSerializer(PriceList.objects.all(), many=True).data)

    @extend_schema(request=None, responses={201: s.PriceListDetailSerializer})
    def post(self, request):
        """Start a draft, copied from the live list."""
        draft = pricing.create_draft(request.user, request)
        return Response(s.PriceListDetailSerializer(draft).data, status=status.HTTP_201_CREATED)


class _AdminPriceListView(APIView):
    permission_classes = [ManagesCatalogue]

    def _price_list(self, pk: int) -> PriceList:
        price_list = PriceList.objects.filter(pk=pk).first()
        if price_list is None:
            raise ApiError("not_found", "Price list not found.", 404)
        return price_list


class AdminPriceListDetail(_AdminPriceListView):
    @extend_schema(responses=s.PriceListDetailSerializer)
    def get(self, request, pk: int):
        return Response(s.PriceListDetailSerializer(self._price_list(pk)).data)

    @extend_schema(request=s.PriceListSerializer(partial=True), responses=s.PriceListSerializer)
    def patch(self, request, pk: int):
        """Change a draft's hub weight tolerance or minimum pickup value."""
        data = s.PriceListSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        price_list = pricing.update_settings(
            self._price_list(pk), request.user, request, **data.validated_data
        )
        return Response(s.PriceListSerializer(price_list).data)

    @extend_schema(responses={204: None})
    def delete(self, request, pk: int):
        """Discard a draft."""
        pricing.discard(self._price_list(pk), request.user, request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class AdminPriceListPrices(_AdminPriceListView):
    @extend_schema(request=s.PriceSheetSerializer, responses=s.PriceListDetailSerializer)
    def put(self, request, pk: int):
        """Replace a draft's whole price sheet."""
        data = s.PriceSheetSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        price_list = pricing.replace_prices(
            self._price_list(pk),
            data.validated_data["entries"],
            data.validated_data["bulk_rates"],
            request.user,
            request,
        )
        return Response(s.PriceListDetailSerializer(price_list).data)


class AdminPriceListPublish(_AdminPriceListView):
    @extend_schema(request=None, responses=s.PriceListSerializer)
    def post(self, request, pk: int):
        """Make a draft the live list; the list that was live is retired."""
        price_list = pricing.publish(self._price_list(pk), request.user, request)
        return Response(s.PriceListSerializer(price_list).data)
