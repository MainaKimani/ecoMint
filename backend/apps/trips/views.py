from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import AdminProfile
from apps.accounts.permissions import IsAdmin
from config.api import ApiError

from . import rates
from .models import RiderRateAgreement
from .serializers import RateAgreementCreateSerializer, RateAgreementSerializer

# Agreeing riders' rates is part of running riders: Ops and Super admins.
ManagesRates = IsAdmin(AdminProfile.AdminRole.OPS)


class AdminRiderRateAgreements(APIView):
    permission_classes = [ManagesRates]

    @extend_schema(responses=RateAgreementSerializer(many=True))
    def get(self, request, rider_id: int):
        """A rider's agreements, newest first: the first is in force or upcoming."""
        agreements = RiderRateAgreement.objects.filter(rider_id=rider_id).select_related(
            "created_by"
        )
        return Response(RateAgreementSerializer(agreements, many=True).data)

    @extend_schema(request=RateAgreementCreateSerializer, responses={201: RateAgreementSerializer})
    def post(self, request, rider_id: int):
        """Record a new agreement from today or later; the current one ends the day
        before. 409 `rider_not_approved` or `starts_too_early`."""
        data = RateAgreementCreateSerializer(data=request.data, context={"request": request})
        data.is_valid(raise_exception=True)
        agreement = rates.record(rider_id, request.user, request, **data.validated_data)
        return Response(RateAgreementSerializer(agreement).data, status=status.HTTP_201_CREATED)


class AdminRateAgreementDetail(APIView):
    permission_classes = [ManagesRates]

    def _agreement(self, pk: int) -> RiderRateAgreement:
        agreement = RiderRateAgreement.objects.select_related("created_by").filter(pk=pk).first()
        if agreement is None:
            raise ApiError("not_found", "Rate agreement not found.", 404)
        return agreement

    @extend_schema(responses=RateAgreementSerializer)
    def get(self, request, pk: int):
        return Response(RateAgreementSerializer(self._agreement(pk)).data)

    @extend_schema(responses={204: None})
    def delete(self, request, pk: int):
        """Delete the latest agreement before it is used, reopening the one before."""
        rates.delete(self._agreement(pk), request.user, request)
        return Response(status=status.HTTP_204_NO_CONTENT)
