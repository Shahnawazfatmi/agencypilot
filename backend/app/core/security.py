"""Password hashing and JWT tokens."""
from datetime import timedelta

import bcrypt
import jwt

from app.core.config import get_settings
from app.core.db import utcnow

ROLES = ("owner", "admin", "media_buyer", "analyst", "sales")
APPROVER_ROLES = ("owner", "admin", "media_buyer")
PII_ROLES = ("owner", "admin", "media_buyer", "sales")
ADMIN_ROLES = ("owner", "admin")


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str | None) -> bool:
    if not password_hash:
        return False
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def create_access_token(user_id: str, agency_id: str) -> str:
    s = get_settings()
    payload = {
        "sub": user_id,
        "agency": agency_id,
        "exp": utcnow() + timedelta(minutes=s.jwt_expire_minutes),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> dict:
    return jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
