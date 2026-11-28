from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session
from backend.db.session import get_db
from backend.security.media import private_key, check_media_owner, read_media

router = APIRouter()


@router.get('/{key:path}')
def preview(key: str, db: Session = Depends(get_db)):
    key = private_key('/media-files/' + key)
    check_media_owner(db, key, db.info['tenant_id'])
    data, mime = read_media(key)
    # SVG/HTML must never execute in the application's origin.
    if mime not in {'image/png', 'image/jpeg', 'image/webp', 'image/gif', 'video/mp4'}:
        mime = 'application/octet-stream'
    return Response(data, media_type=mime, headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff', 'Content-Security-Policy': "default-src 'none'; sandbox", 'Content-Disposition': 'inline' if mime != 'application/octet-stream' else 'attachment'})
