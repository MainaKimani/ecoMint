"""Every API error has one shape:

    {"error": {"code": "pickup_not_open", "message": "...", "fields": {...}}}

Codes are stable strings the apps can branch on. Raise ApiError for business rules;
DRF's own exceptions (validation, auth, throttling) are reshaped here too.
"""

from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.views import exception_handler as drf_exception_handler


class ApiError(APIException):
    status_code = status.HTTP_400_BAD_REQUEST

    def __init__(self, code: str, message: str, status_code: int | None = None):
        super().__init__(detail=message, code=code)
        self.error_code = code
        if status_code is not None:
            self.status_code = status_code


def _first_message(detail) -> str:
    if isinstance(detail, list | tuple) and detail:
        return _first_message(detail[0])
    if isinstance(detail, dict) and detail:
        return _first_message(next(iter(detail.values())))
    return str(detail)


def exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    if response is None:
        return None  # unexpected errors stay 500 and reach Sentry

    if isinstance(exc, ValidationError):
        detail = exc.detail
        fields = detail if isinstance(detail, dict) else {}
        non_field = fields.pop("non_field_errors", None) if fields else None
        error = {
            "code": "invalid",
            "message": _first_message(non_field or detail),
            "fields": fields,
        }
    elif isinstance(exc, Http404):  # get_object_or_404 and generic views' lookups
        error = {"code": "not_found", "message": "Not found.", "fields": {}}
    else:
        code = getattr(exc, "error_code", None) or (
            exc.get_codes() if isinstance(exc, APIException) else "error"
        )
        if not isinstance(code, str):
            code = "error"
        error = {"code": code, "message": _first_message(response.data), "fields": {}}

    response.data = {"error": error}
    return response


def int_param(request, name: str) -> int | None:
    """An optional whole-number query parameter, e.g. ?rider=12. A malformed value is a
    400 in the usual shape rather than a database error."""
    raw = request.query_params.get(name)
    if raw in (None, ""):
        return None
    try:
        return int(raw)
    except ValueError:
        raise ApiError("invalid", f"{name} must be a whole number.") from None
