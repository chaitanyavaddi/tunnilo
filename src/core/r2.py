"""Cloudflare R2 — private object storage, over the S3 API.

Private on purpose: what lands here is an org's own work, so nothing is ever
served from the bucket directly. A file is handed out as a presigned link that
stops working, which is what lets the next routine step read the last one's
output without the bucket being open to the world.

Not configured is a normal state (local dev, a deployment that has not set the
keys yet): `configured()` says so and callers fall back rather than fail.
"""
from functools import lru_cache

import boto3
from botocore.config import Config
from django.conf import settings

# Long enough for a routine step to be queued behind others and still open the
# link; short enough that a link copied out of a log is dead by tomorrow.
LINK_SECONDS = 6 * 60 * 60


def configured() -> bool:
    return all((settings.R2_ACCOUNT_ID, settings.R2_ACCESS_KEY_ID,
                settings.R2_SECRET_ACCESS_KEY, settings.R2_BUCKET))


def _endpoint() -> str:
    jurisdiction = f'{settings.R2_JURISDICTION}.' if settings.R2_JURISDICTION else ''
    return f'https://{settings.R2_ACCOUNT_ID}.{jurisdiction}r2.cloudflarestorage.com'


@lru_cache(maxsize=1)
def _client():
    return boto3.client(
        's3',
        endpoint_url=_endpoint(),
        aws_access_key_id=settings.R2_ACCESS_KEY_ID,
        aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
        region_name='auto',
        config=Config(signature_version='s3v4', retries={'max_attempts': 3}),
    )


def put(key: str, data: bytes, content_type: str) -> None:
    _client().put_object(
        Bucket=settings.R2_BUCKET, Key=key, Body=data,
        ContentType=content_type or 'application/octet-stream')


def get(key: str) -> bytes:
    return _client().get_object(Bucket=settings.R2_BUCKET, Key=key)['Body'].read()


def delete(key: str) -> None:
    _client().delete_object(Bucket=settings.R2_BUCKET, Key=key)


def presigned_url(key: str, seconds: int = LINK_SECONDS) -> str:
    return _client().generate_presigned_url(
        'get_object', Params={'Bucket': settings.R2_BUCKET, 'Key': key},
        ExpiresIn=seconds)
