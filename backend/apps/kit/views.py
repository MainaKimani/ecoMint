from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import AdminProfile
from apps.accounts.permissions import IsAdmin
from config.api import ApiError, int_param

from . import services
from .holders import HolderSerializer
from .models import KitItem
from .serializers import KitItemSerializer, ReturnSerializer

# Kit is part of running riders and hubs: Ops and Super admins.
ManagesKit = IsAdmin(AdminProfile.AdminRole.OPS)


def _item(pk: int) -> KitItem:
    item = KitItem.objects.select_related("rider", "hub").filter(pk=pk).first()
    if item is None:
        raise ApiError("not_found", "Kit item not found.", 404)
    return item


class AdminKitList(APIView):
    permission_classes = [ManagesKit]

    @extend_schema(
        parameters=[
            OpenApiParameter("kind", enum=KitItem.Kind.values),
            OpenApiParameter("status", enum=KitItem.Status.values),
            OpenApiParameter("rider", int, description="Only what this rider holds."),
            OpenApiParameter("hub", int, description="Only what this hub holds."),
        ],
        responses=KitItemSerializer(many=True),
    )
    def get(self, request):
        """The register, filterable; e.g. ?rider=12 lists what to collect when a rider
        leaves."""
        items = KitItem.objects.select_related("rider", "hub")
        for param in ("kind", "status"):
            if value := request.query_params.get(param):
                items = items.filter(**{param: value})
        for param in ("rider", "hub"):
            if (value := int_param(request, param)) is not None:
                items = items.filter(**{param: value})
        return Response(KitItemSerializer(items, many=True).data)

    @extend_schema(request=KitItemSerializer, responses={201: KitItemSerializer})
    def post(self, request):
        """Register an item; it starts in stock. 409 `serial_exists`."""
        data = KitItemSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        fields = {k: v for k, v in data.validated_data.items() if k != "status"}
        item = services.register(request.user, request, **fields)
        return Response(KitItemSerializer(item).data, status=status.HTTP_201_CREATED)


class AdminKitDetail(APIView):
    permission_classes = [ManagesKit]

    @extend_schema(responses=KitItemSerializer)
    def get(self, request, pk: int):
        return Response(KitItemSerializer(_item(pk)).data)

    @extend_schema(request=KitItemSerializer(partial=True), responses=KitItemSerializer)
    def patch(self, request, pk: int):
        """Edit serial or notes, or set in stock / in repair / retired (not while issued)."""
        item = _item(pk)
        data = KitItemSerializer(item, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        item = services.update(item, request.user, request, **data.validated_data)
        return Response(KitItemSerializer(item).data)


class AdminKitIssue(APIView):
    permission_classes = [ManagesKit]

    @extend_schema(request=HolderSerializer, responses=KitItemSerializer)
    def post(self, request, pk: int):
        """Give an in-stock item to an approved rider or a hub."""
        data = HolderSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        item = services.issue(
            _item(pk),
            data.validated_data["rider"],
            data.validated_data["hub"],
            request.user,
            request,
        )
        return Response(KitItemSerializer(item).data)


class AdminKitReturn(APIView):
    permission_classes = [ManagesKit]

    @extend_schema(request=ReturnSerializer, responses=KitItemSerializer)
    def post(self, request, pk: int):
        """Take an item back into stock, or into repair."""
        data = ReturnSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        item = services.return_item(
            _item(pk), request.user, request, to_repair=data.validated_data["to_repair"]
        )
        return Response(KitItemSerializer(item).data)
