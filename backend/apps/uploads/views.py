from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsRiderApplicant
from config import storage

from . import services
from .serializers import UploadFormSerializer, UploadRequestSerializer


class UploadView(APIView):
    """Signed upload forms. Rider applicants only for now (their documents); Minters
    join when item photos are added."""

    permission_classes = [IsRiderApplicant]

    @extend_schema(request=UploadRequestSerializer, responses={201: UploadFormSerializer})
    def post(self, request):
        data = UploadRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        content_type = data.validated_data["content_type"]
        key = services.new_key(data.validated_data["purpose"], request.user, content_type)
        form = storage.upload_form(key, content_type)
        body = {"key": key, **form, "expires_in": storage.URL_LIFETIME}
        return Response(UploadFormSerializer(body).data, status=status.HTTP_201_CREATED)
