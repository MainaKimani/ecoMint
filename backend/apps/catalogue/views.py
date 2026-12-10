from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.generics import GenericAPIView
from rest_framework.mixins import ListModelMixin
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import AdminProfile
from apps.accounts.permissions import IsAdmin
from apps.audit import services as audit

from . import serializers as s
from .models import Brand, Category, ConditionGrade, DeviceModel

# Pricing and the catalogue are an operations job (PRD 6.4): Ops and Super admins.
ManagesCatalogue = IsAdmin(AdminProfile.AdminRole.OPS)


class CatalogueView(APIView):
    """Any active account: Minters to book, Riders at the doorstep, Hub Agents to grade."""

    @extend_schema(responses=s.CatalogueSerializer)
    def get(self, request):
        catalogue = {
            "categories": Category.objects.filter(active=True),
            "brands": Brand.objects.filter(active=True),
            "models": DeviceModel.objects.filter(
                active=True, brand__active=True, category__active=True
            ),
            "conditions": ConditionGrade.objects.filter(active=True),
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
