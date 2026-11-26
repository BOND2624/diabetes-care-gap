"""Password hashing and signed access tokens."""

import secrets
from datetime import timedelta

import bcrypt
import jwt

from app.core.config import get_settings
from app.core.database import utc_now

TOKEN_ALGORITHM = "HS256"
TEMPORARY_PASSWORD_BYTES = 12  # 16 characters once encoded


def generate_temporary_password() -> str:
    """Random, so nobody chooses it and two people never share one."""
    return secrets.token_urlsafe(TEMPORARY_PASSWORD_BYTES)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())


def create_token(user_id: str, role: str) -> str:
    settings = get_settings()
    expires_at = utc_now() + timedelta(minutes=settings.token_expire_minutes)
    claims = {"sub": user_id, "role": role, "exp": expires_at}
    return jwt.encode(claims, settings.token_secret, algorithm=TOKEN_ALGORITHM)


def decode_token(token: str) -> dict[str, str]:
    """Raises jwt.InvalidTokenError when the token is forged or expired."""
    return jwt.decode(token, get_settings().token_secret, algorithms=[TOKEN_ALGORITHM])
