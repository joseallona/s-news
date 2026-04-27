from fastapi import HTTPException, Query, Request, Security
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

_scheme = HTTPBearer(auto_error=False)


def require_api_key(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Security(_scheme),
    api_key: str | None = Query(None, description='API key (alternative to Authorization header)'),
):
    from apps.jobs.models import APIKey
    from django.utils import timezone

    raw = None
    if credentials:
        raw = credentials.credentials
    elif api_key:
        raw = api_key

    if not raw:
        raise HTTPException(status_code=403, detail='No API key provided')

    key = APIKey.verify(raw)
    if not key:
        raise HTTPException(status_code=401, detail='Invalid or inactive API key')

    APIKey.objects.filter(pk=key.pk).update(last_used_at=timezone.now())
    return key
