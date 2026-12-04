import base64
import hashlib
from cryptography.fernet import Fernet, InvalidToken
from app.core.config import get_settings


class CredentialCipher:
    """Encrypts and decrypts database credentials using Fernet symmetric encryption."""

    def __init__(self, key: str | None = None) -> None:
        raw_key = key if key is not None else get_settings().ENCRYPTION_KEY
        if raw_key:
            key_bytes = raw_key.encode("utf-8")
        else:
            # Deterministic local development fallback key (override via ENCRYPTION_KEY in production)
            digest = hashlib.sha256(b"querydoctor-local-dev-key-change-in-prod").digest()
            key_bytes = base64.urlsafe_b64encode(digest)
        self._fernet = Fernet(key_bytes)

    def encrypt(self, plaintext: str) -> str:
        if not plaintext:
            return ""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        if not ciphertext:
            return ""
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Unable to decrypt stored database credentials.") from exc


def get_cipher() -> CredentialCipher:
    return CredentialCipher()
