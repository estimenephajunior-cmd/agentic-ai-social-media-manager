"""RFC 6238 TOTP with one-use counters and one-use recovery codes."""
import base64
import hashlib
import hmac
import secrets
import struct
import time

from sqlalchemy import update
from backend.models.user import User
from backend.security.crypto import decrypt_token


def code_at(secret: str, counter: int) -> str:
    key = base64.b32decode(secret + '=' * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack('>Q', counter), hashlib.sha1).digest()
    start = digest[-1] & 15
    return str((struct.unpack('>I', digest[start:start + 4])[0] & 0x7fffffff) % 1000000).zfill(6)


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')


def recovery_hash(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


def check_code(db, user: User, code: str, *, pending: bool = False) -> bool:
    # Serialize code consumption without PostgreSQL JSON equality operators.
    db.query(User).filter(User.id == user.id).update({User.daily_text_limit: User.daily_text_limit}, synchronize_session=False)
    db.refresh(user, ['totp_secret', 'totp_pending_secret', 'totp_last_counter', 'recovery_code_hashes'])
    encrypted = user.totp_pending_secret if pending else user.totp_secret
    if not encrypted:
        return False
    secret = decrypt_token(encrypted)
    counter = int(time.time()) // 30
    for candidate in (counter, counter - 1, counter + 1):
        if candidate < 0 or not hmac.compare_digest(code_at(secret, candidate), code.strip()):
            continue
        old = user.totp_last_counter
        if old is not None and candidate <= old:
            return False
        changed = db.execute(update(User).where(User.id == user.id, User.totp_last_counter == old).values(totp_last_counter=candidate).execution_options(synchronize_session=False)).rowcount
        if changed:
            db.expire(user, ['totp_last_counter'])
        return bool(changed)
    if pending:
        return False
    hashes = list(user.recovery_code_hashes or [])
    digest = recovery_hash(code)
    match = next((x for x in hashes if hmac.compare_digest(x, digest)), None)
    if match is None:
        return False
    remaining = [x for x in hashes if x != match]
    user.recovery_code_hashes = remaining
    db.flush()
    return True
