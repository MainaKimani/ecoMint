"""Files in MinIO (S3 API): one private bucket, reached only through presigned URLs.

Apps never stream files through the API. A phone uploads straight to MinIO with a
short-lived signed form, and a reader downloads with a short-lived signed link. Both
last URL_LIFETIME seconds, so a leaked link soon stops working.

Two clients, because the address differs by who uses it: the API talks to MinIO over
the internal network (S3_ENDPOINT_URL), while signed URLs must name the address phones
and browsers can reach (S3_PUBLIC_URL). Signing needs no network call, so the public
client is only ever used to sign.
"""

from functools import cache

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError
from django.conf import settings

URL_LIFETIME = 5 * 60
# Photos are compressed on the phone to ≤ 1280 px JPEG, well under 1 MB; 10 MB leaves
# room for an uncompressed fallback while stopping someone filling the disk.
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


@cache
def _client(public: bool):
    return boto3.client(
        "s3",
        endpoint_url=settings.S3_PUBLIC_URL if public else settings.S3_ENDPOINT_URL,
        aws_access_key_id=settings.S3_ACCESS_KEY,
        aws_secret_access_key=settings.S3_SECRET_KEY,
        region_name="us-east-1",  # MinIO's default; required for signing
        # Path-style URLs (host/bucket/key): MinIO has no per-bucket DNS names.
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def upload_form(key: str, content_type: str) -> dict:
    """A signed form the client POSTs the file to: {"url": ..., "fields": {...}}.

    The client sends every field back unchanged, plus the file as `file`. The
    signature pins the key, the content type and the size range, so the form can't be
    reused to write a different file, a different type or a huge one."""
    return _client(public=True).generate_presigned_post(
        Bucket=settings.FILES_BUCKET,
        Key=key,
        Fields={"Content-Type": content_type},
        Conditions=[
            {"Content-Type": content_type},
            ["content-length-range", 1, MAX_UPLOAD_BYTES],
        ],
        ExpiresIn=URL_LIFETIME,
    )


def download_url(key: str) -> str:
    """A link that opens the file for URL_LIFETIME seconds."""
    return _client(public=True).generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.FILES_BUCKET, "Key": key},
        ExpiresIn=URL_LIFETIME,
    )


def exists(key: str) -> bool:
    """Whether a file was actually uploaded under this key."""
    try:
        _client(public=False).head_object(Bucket=settings.FILES_BUCKET, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return False
        raise
    return True


def ensure_bucket() -> bool:
    """Creates the bucket if missing. Returns True if it had to be created."""
    client = _client(public=False)
    try:
        client.head_bucket(Bucket=settings.FILES_BUCKET)
    except ClientError:
        client.create_bucket(Bucket=settings.FILES_BUCKET)
        return True
    return False
