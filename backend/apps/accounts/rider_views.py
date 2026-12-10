"""Rider sign-up, the rider's own application, and the Admin review queue."""

from django.db import transaction
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from config import ratelimit
from config.api import ApiError
from config.encryption import blind_index
from config.net import client_ip

from . import rider_serializers as s
from . import riders, tokens
from .models import AdminProfile, RiderProfile
from .permissions import IsAdmin, IsRiderApplicant
from .serializers import TokenPairSerializer

# Reviewing riders is a people-operations job: Ops and Super admins.
ReviewsRiders = IsAdmin(AdminProfile.AdminRole.OPS)


class RiderSignUpView(APIView):
    """ "Become a Rider": creates an account waiting for approval and signs it in, so
    the app can go straight on to the application."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=s.RiderSignUpSerializer, responses={201: TokenPairSerializer})
    def post(self, request):
        ratelimit.consume(ratelimit.SIGN_UP_IP, client_ip(request))
        data = s.RiderSignUpSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        fields = data.validated_data
        user = riders.sign_up(
            fields["email"], fields["password"], fields["name"], fields["phone"], request
        )
        refresh = tokens.issue(user, tokens.MOBILE)
        body = {"access": str(refresh.access_token), "refresh": str(refresh)}
        return Response(body, status=status.HTTP_201_CREATED)


class OwnApplicationView(APIView):
    """The signed-in rider's application. Pending and approved riders only."""

    permission_classes = [IsRiderApplicant]

    @extend_schema(responses=s.OwnApplicationSerializer)
    def get(self, request):
        """404 `not_found` until the first application is submitted."""
        profile = RiderProfile.objects.filter(user=request.user).first()
        if profile is None:
            raise ApiError("not_found", "No application yet.", 404)
        return Response(s.OwnApplicationSerializer(profile).data)

    @extend_schema(request=s.RiderApplicationSerializer, responses=s.OwnApplicationSerializer)
    def put(self, request):
        """Submit the application, or a corrected one after a rejection. 409
        `application_under_review` or `already_approved` otherwise."""
        data = s.RiderApplicationSerializer(data=request.data, context={"request": request})
        data.is_valid(raise_exception=True)
        profile = riders.submit(request.user, data.validated_data, request)
        return Response(s.OwnApplicationSerializer(profile).data)


class AdminApplicationList(APIView):
    permission_classes = [ReviewsRiders]

    @extend_schema(
        parameters=[
            OpenApiParameter(
                "status",
                enum=RiderProfile.Status.values,
                description="Only applications in this state, e.g. submitted for the queue.",
            ),
            OpenApiParameter(
                "national_id",
                description="Find the rider with this national ID number (exact match).",
            ),
        ],
        responses=s.ApplicationSummarySerializer(many=True),
    )
    def get(self, request):
        """Oldest first, so the queue is worked in order."""
        profiles = RiderProfile.objects.select_related("user").order_by("submitted_at")
        wanted = request.query_params.get("status")
        if wanted:
            if wanted not in RiderProfile.Status.values:
                raise ApiError("invalid", f"Unknown status {wanted!r}.")
            profiles = profiles.filter(status=wanted)
        national_id = request.query_params.get("national_id", "").strip()
        if national_id:
            # ID numbers are encrypted, so match on their keyed hash. Exact only:
            # partial or "starts with" searches can't work on a hash.
            profiles = profiles.filter(national_id_hash=blind_index(national_id))
        return Response(s.ApplicationSummarySerializer(profiles, many=True).data)


class AdminApplicationDetail(APIView):
    permission_classes = [ReviewsRiders]

    @extend_schema(responses=s.ApplicationDetailSerializer)
    def get(self, request, pk: int):
        """Full application with ID numbers and 5-minute document links. Audited."""
        profile = RiderProfile.objects.select_related("user", "reviewed_by").filter(pk=pk).first()
        if profile is None:
            raise ApiError("not_found", "Rider application not found.", 404)
        with transaction.atomic():
            riders.record_viewed(profile, request.user, request)
        return Response(s.ApplicationDetailSerializer(profile).data)


class AdminApplicationApprove(APIView):
    permission_classes = [ReviewsRiders]

    @extend_schema(request=None, responses=s.ApplicationSummarySerializer)
    def post(self, request, pk: int):
        """Approve and activate the rider. 409 `not_under_review` unless submitted."""
        profile = riders.approve(pk, request.user, request)
        return Response(s.ApplicationSummarySerializer(profile).data)


class AdminApplicationReject(APIView):
    permission_classes = [ReviewsRiders]

    @extend_schema(request=s.RejectSerializer, responses=s.ApplicationSummarySerializer)
    def post(self, request, pk: int):
        """Turn the application back with a reason the rider sees."""
        data = s.RejectSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        profile = riders.reject(pk, request.user, data.validated_data["reason"], request)
        return Response(s.ApplicationSummarySerializer(profile).data)
