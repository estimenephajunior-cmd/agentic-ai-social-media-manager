"""Encrypt legacy page tokens or rotate stored credentials atomically.

python -m backend.security.migrate_tokens --encrypt-legacy
For rotation also set PREVIOUS_TOKEN_ENCRYPTION_KEY in the process environment.
Never pass key material as a command-line argument.
"""
import argparse
import os

from cryptography.fernet import Fernet, InvalidToken

from backend.db.session import SessionLocal
from backend.models.page import Page
from backend.models.user import User
from backend.security.crypto import _fernet


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--encrypt-legacy", action="store_true", help="Explicitly allow converting plaintext page tokens")
    args = parser.parse_args()
    current = _fernet()
    previous_raw = os.getenv("PREVIOUS_TOKEN_ENCRYPTION_KEY")
    previous = Fernet(previous_raw.encode()) if previous_raw else current
    with SessionLocal() as db:
        rows = db.query(Page).with_for_update().all()
        converted = []
        for row in rows:
            try:
                plaintext = previous.decrypt(row.access_token.encode())
            except InvalidToken:
                # A token already encrypted by the new key does not need rewriting.
                try:
                    current.decrypt(row.access_token.encode())
                    continue
                except InvalidToken:
                    if row.access_token.startswith("gAAAA") or not args.encrypt_legacy:
                        raise RuntimeError(f"Cannot decrypt page {row.id}; no tokens changed") from None
                    plaintext = row.access_token.encode()
            converted.append((row, current.encrypt(plaintext).decode()))
        for row, encrypted in converted:
            row.access_token = encrypted
        rotated_authenticators = 0
        if previous_raw:
            users = db.query(User).filter((User.totp_secret.is_not(None)) | (User.totp_pending_secret.is_not(None))).with_for_update().all()
            for user in users:
                for field in ('totp_secret', 'totp_pending_secret'):
                    value = getattr(user, field)
                    if not value:
                        continue
                    try:
                        plaintext = previous.decrypt(value.encode())
                    except InvalidToken:
                        try:
                            current.decrypt(value.encode())
                            continue
                        except InvalidToken:
                            raise RuntimeError(f'Cannot decrypt authenticator for account {user.id}; no credentials changed') from None
                    setattr(user, field, current.encrypt(plaintext).decode())
                    rotated_authenticators += 1
        db.commit()
    print(f"Migrated {len(converted)} page tokens. Disable ALLOW_LEGACY_PLAINTEXT_TOKENS after verification.")
    if previous_raw:
        print(f'Rotated {rotated_authenticators} authenticator records.')


if __name__ == "__main__":
    main()
