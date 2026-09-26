"""Encrypts bot tokens / signing secrets before they hit the DB.

Key is derived from SECRET_KEY rather than a new env var — one less thing to
configure. ponytail: this ties secret rotation to SECRET_KEY rotation (which
would make stored tokens undecryptable); add a dedicated
CHANNELS_ENCRYPTION_KEY if independent rotation is ever needed.
"""
import base64
import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


@lru_cache
def _fernet() -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest())
    return Fernet(key)


def encrypt_secret(raw: str) -> str:
    return _fernet().encrypt(raw.encode()).decode() if raw else ''


def decrypt_secret(token: str) -> str:
    if not token:
        return ''
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return ''
