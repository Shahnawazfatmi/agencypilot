"""Encryption for Meta tokens and lead PII, plus keyed hashing for duplicate detection.

MVP uses a Fernet key from the environment. Before onboarding outside agencies,
replace with KMS envelope encryption (the key_version column already supports rotation).
"""
import hashlib
import hmac
import json

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


class EncryptionNotConfigured(RuntimeError):
    pass


def _fernet() -> Fernet:
    key = get_settings().encryption_key
    if not key:
        raise EncryptionNotConfigured(
            "ENCRYPTION_KEY is not set. Generate one with: python -m app.scripts.genkey"
        )
    return Fernet(key.encode())


def key_version() -> str:
    return get_settings().encryption_key_version


def encrypt_str(value: str) -> bytes:
    return _fernet().encrypt(value.encode("utf-8"))


def decrypt_str(token: bytes) -> str:
    try:
        return _fernet().decrypt(bytes(token)).decode("utf-8")
    except InvalidToken as exc:  # wrong key or tampered data
        raise ValueError("Could not decrypt value (wrong ENCRYPTION_KEY?)") from exc


def encrypt_json(obj) -> bytes:
    return encrypt_str(json.dumps(obj, ensure_ascii=False))


def decrypt_json(token: bytes):
    return json.loads(decrypt_str(token))


def pii_hash(value: str) -> str:
    """Keyed hash so duplicates can be found without storing plaintext."""
    secret = hashlib.sha256(b"pii-hash:" + get_settings().encryption_key.encode()).digest()
    return hmac.new(secret, value.strip().lower().encode("utf-8"), hashlib.sha256).hexdigest()
