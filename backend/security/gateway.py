"""Accept gateway identity only with a fresh method/path-bound HMAC.

Uvicorn must run with --no-proxy-headers; raw forwarding headers are ignored.
"""
import hashlib
import hmac
import time
from config.settings import settings


def verified_client(request) -> str | None:
    secret = settings.proxy_shared_secret
    if not secret:
        return None
    stamp = request.headers.get('x-agentic-timestamp', '')
    identity = request.headers.get('x-agentic-client', '')
    signature = request.headers.get('x-agentic-signature', '')
    try:
        if abs(time.time() - int(stamp)) > 30 or not identity or len(identity) > 200:
            return None
    except ValueError:
        return None
    path = request.url.path + ('?' + request.url.query if request.url.query else '')
    payload = '\n'.join((stamp, request.method, path, identity))
    expected = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return identity if hmac.compare_digest(expected, signature) else None
