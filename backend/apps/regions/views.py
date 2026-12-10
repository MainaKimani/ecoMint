from django.contrib.gis.geos import Point
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import AdminProfile
from apps.accounts.permissions import IsAdmin
from config.api import ApiError

from . import riders, schedules, services
from . import serializers as s
from .models import CollectionDay, CollectionSchedule, Region, RegionRider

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


def _get(model, pk: int, label: str):
    """The row or a 404 in the API's error shape."""
    obj = model.objects.filter(pk=pk).first()
    if obj is None:
        raise ApiError("not_found", f"{label} not found.", 404)
    return obj


class AdminRegionDetail(APIView):
    permission_classes = [ManagesRegions]

    def _region(self, pk: int) -> Region:
        return _get(Region, pk, "Region")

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


class AdminScheduleList(APIView):
    """A region's weekly collection schedules."""

    permission_classes = [ManagesRegions]

    @extend_schema(responses=s.ScheduleSerializer(many=True))
    def get(self, request, pk: int):
        region = _get(Region, pk, "Region")
        return Response(s.ScheduleSerializer(region.schedules.all(), many=True).data)

    @extend_schema(request=s.ScheduleSerializer, responses={201: s.ScheduleSerializer})
    def post(self, request, pk: int):
        """Add a weekly day. The region's bookable days are rebuilt straight away."""
        region = _get(Region, pk, "Region")
        data = s.ScheduleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        schedule = schedules.create_schedule(region, request.user, request, **data.validated_data)
        return Response(s.ScheduleSerializer(schedule).data, status=status.HTTP_201_CREATED)


class AdminScheduleDetail(APIView):
    permission_classes = [ManagesRegions]

    @extend_schema(request=s.ScheduleSerializer(partial=True), responses=s.ScheduleSerializer)
    def patch(self, request, pk: int):
        """Change or switch off a schedule. Its future open days are rebuilt; skipped
        and extra days stay as they are. Schedules are switched off, never deleted."""
        schedule = _get(CollectionSchedule, pk, "Schedule")
        data = s.ScheduleSerializer(schedule, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        schedule = schedules.update_schedule(schedule, request.user, request, **data.validated_data)
        return Response(s.ScheduleSerializer(schedule).data)


class AdminCollectionDayList(APIView):
    """A region's collection days from today on, skipped ones included."""

    permission_classes = [ManagesRegions]

    @extend_schema(responses=s.CollectionDaySerializer(many=True))
    def get(self, request, pk: int):
        region = _get(Region, pk, "Region")
        days = region.collection_days.filter(date__gte=timezone.localdate())
        return Response(s.CollectionDaySerializer(days, many=True).data)

    @extend_schema(request=s.ExtraDaySerializer, responses={201: s.CollectionDaySerializer})
    def post(self, request, pk: int):
        """Add a one-off extra day. 409 `day_exists` if the date already has one."""
        region = _get(Region, pk, "Region")
        data = s.ExtraDaySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        day = schedules.add_extra_day(region, request.user, request, **data.validated_data)
        return Response(s.CollectionDaySerializer(day).data, status=status.HTTP_201_CREATED)


class AdminCollectionDayDetail(APIView):
    permission_classes = [ManagesRegions]

    @extend_schema(request=s.DayStatusSerializer, responses=s.CollectionDaySerializer)
    def patch(self, request, pk: int):
        """Skip a day or reopen a skipped one, until its booking cutoff."""
        day = _get(CollectionDay, pk, "Collection day")
        data = s.DayStatusSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        day = schedules.set_day_status(day, data.validated_data["status"], request.user, request)
        return Response(s.CollectionDaySerializer(day).data)


class AdminRegionRiders(APIView):
    """The riders who collect in a region, primary first."""

    permission_classes = [ManagesRegions]

    @extend_schema(responses=s.RegionRiderSerializer(many=True))
    def get(self, request, pk: int):
        region = _get(Region, pk, "Region")
        links = region.rider_links.select_related("rider")
        return Response(s.RegionRiderSerializer(links, many=True).data)

    @extend_schema(request=s.AssignRiderSerializer, responses={201: s.RegionRiderSerializer})
    def post(self, request, pk: int):
        """Assign an approved rider. Making them primary takes it from the current
        primary. 409 `rider_not_approved` or `already_assigned`."""
        region = _get(Region, pk, "Region")
        data = s.AssignRiderSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        link = riders.assign(
            region,
            data.validated_data["rider"],
            data.validated_data["is_primary"],
            request.user,
            request,
        )
        return Response(s.RegionRiderSerializer(link).data, status=status.HTTP_201_CREATED)


class AdminRegionRiderDetail(APIView):
    permission_classes = [ManagesRegions]

    def _link(self, pk: int, rider_id: int) -> RegionRider:
        link = (
            RegionRider.objects.select_related("rider", "region")
            .filter(region_id=pk, rider_id=rider_id)
            .first()
        )
        if link is None:
            raise ApiError("not_found", "This rider isn't assigned to this region.", 404)
        return link

    @extend_schema(request=s.PrimarySerializer, responses=s.RegionRiderSerializer)
    def patch(self, request, pk: int, rider_id: int):
        """Make this rider the region's primary, or stop them being primary."""
        data = s.PrimarySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        link = riders.set_primary(
            self._link(pk, rider_id), data.validated_data["is_primary"], request.user, request
        )
        return Response(s.RegionRiderSerializer(link).data)

    @extend_schema(responses={204: None})
    def delete(self, request, pk: int, rider_id: int):
        """Take the rider off this region."""
        riders.unassign(self._link(pk, rider_id), request.user, request)
        return Response(status=status.HTTP_204_NO_CONTENT)
