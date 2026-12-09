from celery import shared_task
from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .models import User


@shared_task(autoretry_for=(OSError,), retry_backoff=True, max_retries=5)
def send_password_reset_email(user_id: int) -> None:
    user = User.objects.filter(pk=user_id).first()
    if user is None or not user.is_active:
        return
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    # The token is one-time: it stops working once the password changes (or after 1 hour).
    token = default_token_generator.make_token(user)
    link = f"{settings.PASSWORD_RESET_URL}?uid={uid}&token={token}"
    send_mail(
        "Reset your EcoMint password",
        f"Hi {user.name},\n\nUse this link within one hour to choose a new password:\n{link}\n\n"
        "If you didn't ask for this, ignore this email; your password stays the same.",
        None,
        [user.email],
    )


@shared_task(autoretry_for=(OSError,), retry_backoff=True, max_retries=5)
def send_invite_email(invite_id: int, token: str) -> None:
    from .models import Invite

    invite = Invite.objects.select_related("hub").filter(pk=invite_id).first()
    if invite is None or not invite.is_open:
        return
    where = f" at {invite.hub.name}" if invite.hub else ""
    role = "Hub Lead" if invite.is_lead else invite.get_role_display()
    send_mail(
        "You're invited to EcoMint",
        f"Hi {invite.name},\n\nYou've been invited to EcoMint as {role}{where}.\n"
        f"Use this link within 72 hours to set your password:\n"
        f"{settings.INVITE_URL}?token={token}\n",
        None,
        [invite.email],
    )
