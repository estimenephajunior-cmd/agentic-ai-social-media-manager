from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from config.settings import settings


def _fernet() -> Fernet:
    if not settings.token_encryption_key:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY is required to store or use page access tokens")
    return Fernet(settings.token_encryption_key.encode("utf-8"))


def encrypt_token(token: str) -> str:
    """
    Encrypt a token for at-rest storage; a configured key is mandatory.
    """
    f = _fernet()
    return f.encrypt(token.encode("utf-8")).decode("utf-8")


def decrypt_token(value: str) -> str:
    """
    Decrypt a token from storage. Invalid ciphertext never falls back to plaintext.
    An explicit temporary flag permits legacy plaintext during a migration only.
    """
    f = _fernet()
    try:
        return f.decrypt(value.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        if settings.allow_legacy_plaintext_tokens and not value.startswith("gAAAA"):
            return value
        raise RuntimeError("Page token cannot be decrypted; verify TOKEN_ENCRYPTION_KEY or migrate legacy tokens") from None

