from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.tokens import default_token_generator
from django.db import transaction
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit import services as audit
from config import ratelimit
from config.api import ApiError
from config.net import client_ip

from . import invites, serializers, tokens, two_factor
from .models import AdminProfile, Invite, User, normalize_email
from .permissions import IsAdmin
from .tasks import send_invite_email, send_password_reset_email


def _token_response(refresh, client: str, status_code=status.HTTP_200_OK) -> Response:
    body = {"access": str(refresh.access_token)}
    if client == tokens.CONSOLE:
        response = Response(body, status=status_code)
        tokens.set_refresh_cookie(response, refresh)
        return response
    body["refresh"] = str(refresh)
    return Response(body, status=status_code)


class SignInView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        request=serializers.SignInSerializer, responses=serializers.SignInResponseSerializer
    )
    def post(self, request):
        ratelimit.consume(ratelimit.SIGN_IN_IP, client_ip(request))
        data = serializers.SignInSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        email = normalize_email(data.validated_data["email"])
        # Checked before the password, so a locked email can't keep guessing. It works
        # the same whether or not the account exists.
        ratelimit.ensure_not_locked(ratelimit.SIGN_IN_FAILURES, email)
        user = authenticate(request, username=email, password=data.validated_data["password"])
        if user is None:
            ratelimit.record_failure(ratelimit.SIGN_IN_FAILURES, email)
            # Same answer for unknown email, wrong password and suspended account.
            raise ApiError("invalid_credentials", "Email or password is incorrect.", 401)
        ratelimit.reset(ratelimit.SIGN_IN_FAILURES, email)
        if user.requires_two_factor:
            # No tokens yet: the client continues with the challenge at two-factor/verify,
            # or two-factor/setup when the account has no authenticator yet.
            step = "verify" if two_factor.has_authenticator(user) else "setup"
            return Response({"two_factor": step, "challenge": two_factor.make_challenge(user)})
        return _token_response(
            tokens.issue(user, data.validated_data["client"]), data.validated_data["client"]
        )


class RefreshView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=serializers.RefreshSerializer, responses=serializers.TokenPairSerializer)
    def post(self, request):
        data = serializers.RefreshSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        raw = data.validated_data.get("refresh") or request.COOKIES.get(
            settings.REFRESH_COOKIE_NAME
        )
        if not raw:
            raise ApiError("token_invalid", "Your session has ended. Please sign in again.", 401)
        refresh = tokens.rotate(raw)
        return _token_response(refresh, refresh.get(tokens.CLIENT_CLAIM, tokens.MOBILE))


class LogoutView(APIView):
    permission_classes = [AllowAny]  # works even after the access token has expired
    authentication_classes = []

    @extend_schema(request=serializers.RefreshSerializer, responses={204: None})
    def post(self, request):
        data = serializers.RefreshSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        raw = data.validated_data.get("refresh") or request.COOKIES.get(
            settings.REFRESH_COOKIE_NAME
        )
        if raw:
            tokens.revoke(raw)
        response = Response(status=status.HTTP_204_NO_CONTENT)
        tokens.clear_refresh_cookie(response)
        return response


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=serializers.PasswordResetRequestSerializer, responses={202: None})
    def post(self, request):
        ratelimit.consume(ratelimit.RESET_IP, client_ip(request))
        data = serializers.PasswordResetRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        email = normalize_email(data.validated_data["email"])
        try:
            # Past the per-address limit, quietly send nothing: a 429 here would let a
            # caller tell which addresses were asked about.
            ratelimit.consume(ratelimit.RESET_EMAIL, email)
        except ratelimit.TooManyAttempts:
            return Response(status=status.HTTP_202_ACCEPTED)
        user = User.objects.filter(email=email).first()
        if user is not None and user.is_active:
            transaction.on_commit(lambda: send_password_reset_email.delay(user.pk))
        # Same answer whether or not the account exists, so emails can't be probed.
        return Response(status=status.HTTP_202_ACCEPTED)


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=serializers.PasswordResetConfirmSerializer, responses={204: None})
    def post(self, request):
        ratelimit.consume(ratelimit.LINK_IP, client_ip(request))
        data = serializers.PasswordResetConfirmSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = _user_from_uid(data.validated_data["uid"])
        if user is None or not default_token_generator.check_token(
            user, data.validated_data["token"]
        ):
            raise ApiError("reset_link_invalid", "This reset link has expired or was used.")
        serializers.validate_new_password(data.validated_data["new_password"], user)
        with transaction.atomic():
            user.set_password(data.validated_data["new_password"])
            user.save(update_fields=["password"])  # also ends every existing session
            audit.record("account.password_reset", user, actor=user, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


def _user_from_uid(uid: str) -> User | None:
    try:
        pk = int(force_str(urlsafe_base64_decode(uid)))
    except (TypeError, ValueError, OverflowError):
        return None
    return User.objects.filter(pk=pk).first()


class MeView(APIView):
    # Any signed-in account, including a pending rider: the apps use it to route by
    # role and status after sign-in.
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=serializers.MeSerializer)
    def get(self, request):
        return Response(serializers.MeSerializer(request.user).data)


class TwoFactorSetupView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        request=serializers.ChallengeSerializer, responses=serializers.TwoFactorSetupSerializer
    )
    def post(self, request):
        ratelimit.consume(ratelimit.CODE_CHECK_IP, client_ip(request))
        data = serializers.ChallengeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = two_factor.read_challenge(data.validated_data["challenge"])
        device = two_factor.start_setup(user)
        # The secret is shown once, as a QR code, for the authenticator app to scan.
        return Response({"otpauth_uri": device.config_url})


class TwoFactorSetupConfirmView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        request=serializers.ChallengeCodeSerializer,
        responses=serializers.TwoFactorSetupConfirmResponseSerializer,
    )
    def post(self, request):
        ratelimit.consume(ratelimit.CODE_CHECK_IP, client_ip(request))
        data = serializers.ChallengeCodeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = two_factor.read_challenge(data.validated_data["challenge"])
        ratelimit.consume(ratelimit.CODE_CHECK_ACCOUNT, user.pk)
        codes = two_factor.confirm_setup(user, data.validated_data["code"])
        audit.record("account.two_factor_enabled", user, actor=user, request=request)
        client = data.validated_data["client"]
        response = _token_response(tokens.issue(user, client, two_factor=True), client)
        response.data["recovery_codes"] = codes  # shown once; only hashes are stored
        return response


class TwoFactorVerifyView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        request=serializers.ChallengeCodeSerializer, responses=serializers.TokenPairSerializer
    )
    def post(self, request):
        ratelimit.consume(ratelimit.CODE_CHECK_IP, client_ip(request))
        data = serializers.ChallengeCodeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = two_factor.read_challenge(data.validated_data["challenge"])
        ratelimit.consume(ratelimit.CODE_CHECK_ACCOUNT, user.pk)
        two_factor.verify(user, data.validated_data["code"])
        client = data.validated_data["client"]
        return _token_response(tokens.issue(user, client, two_factor=True), client)


class InviteLookupView(APIView):
    """Shows who the invite is for before they choose a password."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        request=serializers.InviteTokenSerializer, responses=serializers.InviteSerializer
    )
    def post(self, request):
        ratelimit.consume(ratelimit.LINK_IP, client_ip(request))
        data = serializers.InviteTokenSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        invite = invites.find_open(data.validated_data["token"])
        return Response(serializers.InviteSerializer(invite).data)


class InviteAcceptView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=serializers.InviteAcceptSerializer, responses={201: None})
    def post(self, request):
        ratelimit.consume(ratelimit.LINK_IP, client_ip(request))
        data = serializers.InviteAcceptSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        invite = invites.find_open(data.validated_data["token"])
        serializers.validate_new_password(
            data.validated_data["password"], User(email=invite.email, name=invite.name)
        )
        invites.accept(data.validated_data["token"], data.validated_data["password"], request)
        # They sign in next; Admins and Hub Leads are then taken through two-factor setup.
        return Response(status=status.HTTP_201_CREATED)


class AdminInviteListView(APIView):
    permission_classes = [IsAdmin(AdminProfile.AdminRole.OPS)]

    @extend_schema(
        request=serializers.InviteCreateSerializer, responses={201: serializers.InviteSerializer}
    )
    def post(self, request):
        data = serializers.InviteCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        invite, token = invites.create(request.user, request, **data.validated_data)
        transaction.on_commit(lambda: send_invite_email.delay(invite.pk, token))
        return Response(serializers.InviteSerializer(invite).data, status=status.HTTP_201_CREATED)


class AdminInviteDetailView(APIView):
    permission_classes = [IsAdmin(AdminProfile.AdminRole.OPS)]

    @extend_schema(responses={204: None})
    def delete(self, request, invite_id: int):
        invite = Invite.objects.filter(pk=invite_id).first()
        if invite is None:
            raise ApiError("not_found", "Invite not found.", 404)
        invites.revoke(invite, request.user, request)
        return Response(status=status.HTTP_204_NO_CONTENT)
