from urllib.parse import urlsplit
from config.settings import settings


def validate_production():
    if settings.environment.lower() in {'local', 'development', 'test'}:
        return
    from cryptography.fernet import Fernet
    if not settings.token_encryption_key:
        raise RuntimeError('Production requires TOKEN_ENCRYPTION_KEY')
    Fernet(settings.token_encryption_key.encode())
    if settings.auth_cookie_secure is False:
        raise RuntimeError('Production requires secure session cookies')
    if not settings.proxy_shared_secret or len(settings.proxy_shared_secret) < 32:
        raise RuntimeError('Production requires a shared gateway secret of at least 32 characters')
    database = urlsplit(settings.database_url)
    if database.scheme.startswith('sqlite') or not database.password or database.password.lower() in {'postgres', 'password', 'admin', 'changeme'}:
        raise RuntimeError('Production requires PostgreSQL with non-default credentials')
    if settings.allow_legacy_plaintext_tokens:
        raise RuntimeError('Disable legacy plaintext token compatibility in production')
    if any(not value.strip().startswith('https://') for value in settings.cors_allow_origins.split(',') if value.strip()):
        raise RuntimeError('Production browser origins must use HTTPS')
