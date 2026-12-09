from django.conf import settings


def client_ip(request) -> str | None:
    """The caller's IP address.

    Behind Caddy (staging and production) X-Forwarded-For holds the address Caddy saw,
    because Caddy overwrites the header. Anywhere else a client could forge it, so the
    socket address is used.
    """
    if request is None:
        return None
    if settings.BEHIND_PROXY:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")
