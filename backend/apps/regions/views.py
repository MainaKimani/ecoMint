from django.contrib.gis.geos import Point
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import AdminProfile
from apps.accounts.permissions import IsAdmin
from config.api import ApiError

from . import serializers as s
from . import services
from .models import Region

# Drawing regions and linking them to hubs is an operations job: Ops and Super admins.
ManagesRegions = IsAdmin(AdminProfile.AdminRole.OPS)


class AdminRegionList(APIView):
    permission_classes = [ManagesRegions]

    @extend_schema(responses=s.RegionSerializer(many=True))
    def get(self, request):
        """Every region, switched off ones included."""
        regions = Region.objects.all()
        return Response(s.RegionSerializer(regions, many=True).data)

    @extend_schema(request=s.RegionSerializer, responses={201: s.RegionSerializer})
    def post(self, request):
        """Create a region. Refused with 409 `region_overlap` if it overlaps another."""
        data = s.RegionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        region = services.create(request.user, request, **data.validated_data)
        return Response(s.RegionSerializer(region).data, status=status.HTTP_201_CREATED)


class AdminRegionDetail(APIView):
    permission_classes = [ManagesRegions]

    def _region(self, pk: int) -> Region:
        region = Region.objects.filter(pk=pk).first()
        if region is None:
            raise ApiError("not_found", "Region not found.", 404)
        return region

    @extend_schema(responses=s.RegionSerializer)
    def get(self, request, pk: int):
        return Response(s.RegionSerializer(self._region(pk)).data)

    @extend_schema(request=s.RegionSerializer(partial=True), responses=s.RegionSerializer)
    def patch(self, request, pk: int):
        """Rename, redraw, change hub or switch on/off. Redrawing is checked for
        overlaps like a new region."""
        region = self._region(pk)
        data = s.RegionSerializer(region, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        region = services.update(region, request.user, request, **data.validated_data)
        return Response(s.RegionSerializer(region).data)


class RegionLookupView(APIView):
    """Any active account. Minters use it to start a booking from their pin."""

    @extend_schema(parameters=[s.LookupQuerySerializer], responses=s.LookupSerializer)
    def get(self, request):
        query = s.LookupQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        point = Point(query.validated_data["lng"], query.validated_data["lat"], srid=4326)
        return Response(s.LookupSerializer({"region": services.lookup(point)}).data)


class AreaInterestView(APIView):
    """Any active account: "notify me when you're in my area"."""

    @extend_schema(request=s.AreaInterestSerializer, responses={201: None})
    def post(self, request):
        data = s.AreaInterestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.register_interest(
            data.validated_data["location"],
            data.validated_data["email"],
            data.validated_data.get("area_name", ""),
            user=request.user,
        )
        return Response(status=status.HTTP_201_CREATED)
