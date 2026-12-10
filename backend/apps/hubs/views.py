from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import AdminProfile
from apps.accounts.permissions import IsAdmin
from config.api import ApiError

from . import services
from .models import Hub
from .serializers import HubSerializer

# Onboarding hubs is an operations job (PRD 6.4 "People"): Ops and Super admins.
ManagesHubs = IsAdmin(AdminProfile.AdminRole.OPS)


class AdminHubListView(APIView):
    permission_classes = [ManagesHubs]

    @extend_schema(responses=HubSerializer(many=True))
    def get(self, request):
        hubs = Hub.objects.order_by("name")
        return Response(HubSerializer(hubs, many=True).data)

    @extend_schema(request=HubSerializer, responses={201: HubSerializer})
    def post(self, request):
        data = HubSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        hub = services.create(request.user, request, **data.validated_data)
        return Response(HubSerializer(hub).data, status=status.HTTP_201_CREATED)


class AdminHubDetailView(APIView):
    permission_classes = [ManagesHubs]

    def _hub(self, hub_id: int) -> Hub:
        hub = Hub.objects.filter(pk=hub_id).first()
        if hub is None:
            raise ApiError("not_found", "Hub not found.", 404)
        return hub

    @extend_schema(responses=HubSerializer)
    def get(self, request, hub_id: int):
        return Response(HubSerializer(self._hub(hub_id)).data)

    @extend_schema(request=HubSerializer(partial=True), responses=HubSerializer)
    def patch(self, request, hub_id: int):
        hub = self._hub(hub_id)
        data = HubSerializer(hub, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        hub = services.update(hub, request.user, request, **data.validated_data)
        return Response(HubSerializer(hub).data)
