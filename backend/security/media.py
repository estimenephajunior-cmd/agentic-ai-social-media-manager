import mimetypes
from pathlib import Path, PurePosixPath
import re
from urllib.parse import unquote, urlsplit
from fastapi import HTTPException
from backend.models.agent import Agent
from config.settings import settings

MAX_MEDIA_BYTES = 24 * 1024 * 1024


def private_key(url: str) -> str | None:
    try:
        parsed = urlsplit(url)
    except ValueError:
        raise HTTPException(400, 'Invalid media URL') from None
    allowed_host = urlsplit(settings.public_base_url or '').netloc
    if parsed.scheme and parsed.netloc not in {allowed_host, 'localhost:8000', '127.0.0.1:8000', 'backend:8000'}:
        return None
    path = unquote(parsed.path)
    if not path.startswith('/media-files/'):
        return None
    key = path[len('/media-files/'):]
    if not key or '\\' in key or any(part in {'.', '..'} for part in key.split('/')) or PurePosixPath(key).is_absolute():
        raise HTTPException(400, 'Invalid private media path')
    return key


def check_media_owner(db, key: str | None, user_id: int):
    if key is None:
        raise HTTPException(404, 'Media not found')
    account_match = re.match(r'user_(\d+)/misc/', key)
    if account_match and int(account_match.group(1)) == user_id:
        return
    match = re.match(r'(?:screenshots/)?agent_(\d+)/', key)
    if not match:
        raise HTTPException(404, 'Media not found')
    agent = db.get(Agent, int(match.group(1)))
    if not agent or agent.user_id != user_id:
        raise HTTPException(404, 'Media not found')


def read_media(key: str) -> tuple[bytes, str]:
    root = Path(settings.media_local_dir).resolve()
    path = (root / key).resolve()
    if root not in path.parents or not path.is_file():
        if settings.media_storage != 's3' or root not in path.parents:
            raise HTTPException(404, 'Media not found')
        from backend.media_engine.storage.s3 import build_s3_storage_from_settings
        store = build_s3_storage_from_settings()
        try:
            obj = store._client.get_object(Bucket=store._cfg.bucket, Key=key)
            stream = obj['Body']
            try:
                if int(obj.get('ContentLength', 0)) > MAX_MEDIA_BYTES:
                    raise HTTPException(413, 'Media exceeds preview limit')
                data = stream.read(MAX_MEDIA_BYTES + 1)
            finally:
                stream.close()
            if len(data) > MAX_MEDIA_BYTES:
                raise HTTPException(413, 'Media exceeds preview limit')
            return data, obj.get('ContentType') or 'application/octet-stream'
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(404, 'Media unavailable') from None
    if path.stat().st_size > MAX_MEDIA_BYTES:
        raise HTTPException(413, 'Media exceeds preview limit')
    return path.read_bytes(), mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
