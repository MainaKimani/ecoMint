from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from config import storage
from config.api import ApiError

from . import services
from .serializers import UploadFormSerializer, UploadRequestSerializer


class MayUploadSomething(BasePermission):
    """Lets in anyone allowed at least one purpose; the purpose actually asked for is
    checked once the request is read. Rider applicants (their documents) and Ops/Super
    admins (signed rate agreements) for now; Minters join with item photos."""

    def has_permission(self, request, view):
        return any(services.may_upload(purpose, request, view) for purpose in services.PURPOSES)


class UploadView(APIView):
    """Signed upload forms."""

    permission_classes = [MayUploadSomething]

    @extend_schema(request=UploadRequestSerializer, responses={201: UploadFormSerializer})
    def post(self, request):
        data = UploadRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        if not services.may_upload(data.validated_data["purpose"], request, self):
            raise ApiError("permission_denied", "You can't upload files for this.", 403)
        content_type = data.validated_data["content_type"]
        key = services.new_key(data.validated_data["purpose"], request.user, content_type)
        form = storage.upload_form(key, content_type)
        body = {"key": key, **form, "expires_in": storage.URL_LIFETIME}
        return Response(UploadFormSerializer(body).data, status=status.HTTP_201_CREATED)
