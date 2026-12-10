import csv

from django.db.models import Count, Q
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import AdminProfile
from apps.accounts.permissions import IsAdmin
from apps.kit.holders import HolderSerializer
from config.api import ApiError, int_param

from . import tags
from .models import Tag, TagRoll
from .serializers import GenerateRollSerializer, ReasonSerializer, TagRollSerializer, TagSerializer

# Tags are kit: Ops and Super admins.
ManagesTags = IsAdmin(AdminProfile.AdminRole.OPS)


def _rolls():
    """Rolls with their count of unused tags."""
    return TagRoll.objects.select_related("rider", "hub").annotate(
        unused=Count("tags", filter=Q(tags__status=Tag.Status.UNUSED))
    )


def _roll(pk: int) -> TagRoll:
    roll = _rolls().filter(pk=pk).first()
    if roll is None:
        raise ApiError("not_found", "Tag roll not found.", 404)
    return roll


class AdminTagRollList(APIView):
    permission_classes = [ManagesTags]

    @extend_schema(
        parameters=[
            OpenApiParameter("status", enum=TagRoll.Status.values),
            OpenApiParameter("rider", int, description="Only rolls this rider holds."),
            OpenApiParameter("hub", int, description="Only rolls this hub holds."),
        ],
        responses=TagRollSerializer(many=True),
    )
    def get(self, request):
        rolls = _rolls()
        if value := request.query_params.get("status"):
            rolls = rolls.filter(status=value)
        for param in ("rider", "hub"):
            if (value := int_param(request, param)) is not None:
                rolls = rolls.filter(**{param: value})
        return Response(TagRollSerializer(rolls, many=True).data)

    @extend_schema(request=GenerateRollSerializer, responses={201: TagRollSerializer})
    def post(self, request):
        """Generate a roll of new random codes. Export them for the printer next."""
        data = GenerateRollSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        roll = tags.generate_roll(data.validated_data["size"], request.user, request)
        return Response(TagRollSerializer(_roll(roll.pk)).data, status=status.HTTP_201_CREATED)


class AdminTagRollDetail(APIView):
    permission_classes = [ManagesTags]

    @extend_schema(responses=TagRollSerializer)
    def get(self, request, pk: int):
        return Response(TagRollSerializer(_roll(pk)).data)


class AdminTagRollCodes(APIView):
    """The roll's codes as CSV for the printer: one row per sticker, in print order.
    Each sticker shows the code as a QR code (≥ 15 mm) with the code in text below."""

    permission_classes = [ManagesTags]

    @extend_schema(responses={(200, "text/csv"): OpenApiResponse(OpenApiTypes.STR)})
    def get(self, request, pk: int):
        roll = _roll(pk)
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="{roll.label}.csv"'
        writer = csv.writer(response)
        writer.writerow(["roll", "position", "code"])
        for position, code in enumerate(roll.tags.order_by("pk").values_list("code", flat=True), 1):
            writer.writerow([roll.label, position, code])
        return response


class _RollAction(APIView):
    permission_classes = [ManagesTags]


class AdminTagRollReceive(_RollAction):
    @extend_schema(request=None, responses=TagRollSerializer)
    def post(self, request, pk: int):
        """The printed roll is back: put it in stock."""
        tags.receive(_roll(pk), request.user, request)
        return Response(TagRollSerializer(_roll(pk)).data)


class AdminTagRollIssue(_RollAction):
    @extend_schema(request=HolderSerializer, responses=TagRollSerializer)
    def post(self, request, pk: int):
        """Give an in-stock roll to an approved rider or a hub."""
        data = HolderSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        tags.issue(
            _roll(pk),
            data.validated_data["rider"],
            data.validated_data["hub"],
            request.user,
            request,
        )
        return Response(TagRollSerializer(_roll(pk)).data)


class AdminTagRollReturn(_RollAction):
    @extend_schema(request=None, responses=TagRollSerializer)
    def post(self, request, pk: int):
        """Take a roll back into stock with its remaining tags."""
        tags.return_roll(_roll(pk), request.user, request)
        return Response(TagRollSerializer(_roll(pk)).data)


class AdminTagRollVoid(_RollAction):
    @extend_schema(request=ReasonSerializer, responses=TagRollSerializer)
    def post(self, request, pk: int):
        """A lost or destroyed roll: its unused tags become void."""
        data = ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        tags.void_roll(_roll(pk), request.user, request, data.validated_data.get("reason", ""))
        return Response(TagRollSerializer(_roll(pk)).data)


def _tag(code: str) -> Tag:
    tag = (
        Tag.objects.select_related("roll__rider", "roll__hub")
        .filter(code=tags.normalise(code))
        .first()
    )
    if tag is None:
        raise ApiError("not_found", "No tag has this code.", 404)
    return tag


class AdminTagDetail(APIView):
    permission_classes = [ManagesTags]

    @extend_schema(responses=TagSerializer)
    def get(self, request, code: str):
        """Look a code up: its state and who holds its roll. Typed codes are forgiven
        lower case and O/I/L for 0/1/1."""
        return Response(TagSerializer(_tag(code)).data)


class AdminTagVoid(APIView):
    permission_classes = [ManagesTags]

    @extend_schema(request=ReasonSerializer, responses=TagSerializer)
    def post(self, request, code: str):
        """Void one damaged or misprinted sticker."""
        data = ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        tag = tags.void_tag(
            _tag(code), request.user, request, data.validated_data.get("reason", "")
        )
        return Response(TagSerializer(_tag(tag.code)).data)
