"""Symmetric encryption for stored third-party tokens."""

import base64
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken

log = logging.getLogger(__name__)


class TokenCipher:
    def __init__(self, key: str, fallback_secret: str):
        if key:
            self._fernet = Fernet(key.encode())
        else:
            # Derive a key from the session secret so tokens are never stored in plain text.
            log.warning("ENCRYPTION_KEY is not set; deriving one from SESSION_SECRET. Set a dedicated key in .env.")
            derived = base64.urlsafe_b64encode(hashlib.sha256(fallback_secret.encode()).digest())
            self._fernet = Fernet(derived)

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt(value.encode()).decode()

    def decrypt(self, value: str) -> str | None:
        try:
            return self._fernet.decrypt(value.encode()).decode()
        except InvalidToken:
            return None
