"""
MinIO image storage — downloads images from external URLs and stores them locally.

Public URL format: {MINIO_PUBLIC_URL}/{MINIO_BUCKET}/{hash}.{ext}
The hash is SHA-256 of the original URL — ensures idempotency (same URL = same filename).
"""
import hashlib
import io
import logging
import mimetypes
from urllib.parse import urlparse

import httpx
from django.conf import settings
from minio import Minio
from minio.error import S3Error

logger = logging.getLogger(__name__)

_client: Minio | None = None
_bucket_ready = False

_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
    'Accept': 'image/avif,image/webp,image/apng,image/*,*/*;q=0.8',
}
_MAX_BYTES = 10 * 1024 * 1024  # 10 MB cap


def _get_client() -> Minio:
    global _client, _bucket_ready
    if _client is None:
        url = settings.MINIO_URL.replace('http://', '').replace('https://', '')
        secure = settings.MINIO_URL.startswith('https://')
        _client = Minio(
            url,
            access_key=settings.MINIO_ACCESS_KEY,
            secret_key=settings.MINIO_SECRET_KEY,
            secure=secure,
        )
    if not _bucket_ready:
        _ensure_bucket(_client)
    return _client


def _ensure_bucket(client: Minio) -> None:
    global _bucket_ready
    bucket = settings.MINIO_BUCKET
    try:
        if not client.bucket_exists(bucket):
            client.make_bucket(bucket)
            # Set public read policy
            policy = f'''{{
                "Version":"2012-10-17",
                "Statement":[{{
                    "Effect":"Allow",
                    "Principal":{{"AWS":["*"]}},
                    "Action":["s3:GetObject"],
                    "Resource":["arn:aws:s3:::{bucket}/*"]
                }}]
            }}'''
            client.set_bucket_policy(bucket, policy)
        _bucket_ready = True
    except S3Error as exc:
        logger.warning("MinIO bucket setup failed: %s", exc)


def _object_key(url: str) -> str:
    h = hashlib.sha256(url.encode()).hexdigest()[:24]
    ext = _guess_ext(url)
    return f"{h}{ext}"


def _guess_ext(url: str) -> str:
    path = urlparse(url).path.lower()
    for ext in ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.avif'):
        if path.endswith(ext):
            return '.jpg' if ext == '.jpeg' else ext
    return '.jpg'


def store(url: str) -> str:
    """
    Download image from URL and store in MinIO.
    Returns the public MinIO URL, or empty string on failure.
    Idempotent: if the object already exists, returns the URL without re-downloading.
    """
    if not url:
        return ''

    key = _object_key(url)
    bucket = settings.MINIO_BUCKET
    public_url = f"{settings.MINIO_PUBLIC_URL}/{bucket}/{key}"

    try:
        client = _get_client()

        # Check if already stored
        try:
            client.stat_object(bucket, key)
            return public_url
        except S3Error:
            pass  # doesn't exist yet

        # Download
        resp = httpx.get(url, headers=_HEADERS, timeout=15, follow_redirects=True)
        if resp.status_code >= 400:
            logger.debug("Image download failed %d: %s", resp.status_code, url[:80])
            return ''

        data = resp.content[:_MAX_BYTES]
        content_type = resp.headers.get('content-type', 'image/jpeg').split(';')[0].strip()

        # Upload
        client.put_object(
            bucket, key,
            io.BytesIO(data),
            length=len(data),
            content_type=content_type,
        )
        return public_url

    except Exception as exc:
        logger.debug("Image store failed for %s: %s", url[:80], exc)
        return ''


def store_many(images: list[dict]) -> list[dict]:
    """Store all images in a list, updating their URLs in place. Returns updated list."""
    result = []
    for img in images:
        original_url = img.get('url', '')
        stored_url = store(original_url) if original_url else ''
        result.append({**img, 'url': stored_url or original_url})
    return result
