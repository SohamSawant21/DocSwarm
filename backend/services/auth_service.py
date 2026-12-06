import hashlib
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from dotenv import load_dotenv
from fastapi import Response
from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from db.models import RefreshToken, User

load_dotenv()

logger = logging.getLogger(__name__)

ENV = (os.getenv("ENV") or "development").strip().lower()
_raw_secret = os.getenv("JWT_SECRET_KEY") or ""

if ENV == "production" and len(_raw_secret) < 32:
    raise RuntimeError("JWT_SECRET_KEY must be set to at least 32 characters when ENV=production")

if not _raw_secret:
    logger.warning(
        "JWT_SECRET_KEY is not set; using an insecure development-only fallback secret. "
        "Set JWT_SECRET_KEY in your environment before deploying."
    )
    JWT_SECRET_KEY = "docswarm-dev-only-insecure-secret-key-change-me-0001"
else:
    JWT_SECRET_KEY = _raw_secret

JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES") or "15")
REFRESH_TOKEN_EXPIRE_DAYS = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS") or "7")
COOKIE_SECURE = (os.getenv("COOKIE_SECURE") or "false").strip().lower() == "true" or ENV == "production"

REFRESH_COOKIE_NAME = "docswarm_refresh_token"
REFRESH_COOKIE_PATH = "/api/auth"

password_hasher = PasswordHash.recommended()
DUMMY_HASH = password_hasher.hash("docswarm-dummy-password-for-timing-mitigation")


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return password_hasher.verify(plain_password, hashed_password)


def create_access_token(user_id: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "type": "access",
        "iat": now,
        "exp": now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> str:
    try:
        payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
    except jwt.InvalidTokenError as exc:
        raise ValueError("Invalid or expired access token") from exc

    if payload.get("type") != "access":
        raise ValueError("Invalid token type")

    user_id = payload.get("sub")
    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("Invalid token subject")

    return user_id


def hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_refresh_token() -> tuple[str, str]:
    raw_token = secrets.token_urlsafe(48)
    return raw_token, hash_refresh_token(raw_token)


def create_refresh_token_record(db: Session, user_id: str) -> str:
    raw_token, token_hash = generate_refresh_token()
    expires_at = datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    record = RefreshToken(
        user_id=user_id,
        token_hash=token_hash,
        expires_at=expires_at,
    )
    db.add(record)
    db.commit()
    return raw_token


def rotate_refresh_token(db: Session, raw_token: str) -> tuple[User, str]:
    token_hash = hash_refresh_token(raw_token)
    record = db.query(RefreshToken).filter(RefreshToken.token_hash == token_hash).first()

    if record is None:
        raise ValueError("Invalid refresh token")

    now = datetime.now(timezone.utc)

    # Reuse detection: if an already-revoked token is presented again, revoke all active tokens for that user
    if record.revoked_at is not None:
        db.query(RefreshToken).filter(
            RefreshToken.user_id == record.user_id,
            RefreshToken.revoked_at.is_(None),
        ).update({RefreshToken.revoked_at: now}, synchronize_session=False)
        db.commit()
        raise ValueError("Refresh token reuse detected")

    expires_at = record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if expires_at <= now:
        record.revoked_at = now
        db.commit()
        raise ValueError("Refresh token expired")

    user = db.get(User, record.user_id)
    if user is None or not user.is_active:
        record.revoked_at = now
        db.commit()
        raise ValueError("User not found or inactive")

    record.revoked_at = now
    new_raw, new_hash = generate_refresh_token()
    new_record = RefreshToken(
        user_id=user.id,
        token_hash=new_hash,
        expires_at=now + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
    )
    db.add(new_record)
    db.commit()
    return user, new_raw


def revoke_refresh_token(db: Session, raw_token: str) -> None:
    token_hash = hash_refresh_token(raw_token)
    record = db.query(RefreshToken).filter(RefreshToken.token_hash == token_hash).first()
    if record is not None and record.revoked_at is None:
        record.revoked_at = datetime.now(timezone.utc)
        db.commit()


def set_refresh_cookie(response: Response, raw_token: str) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        path=REFRESH_COOKIE_PATH,
        max_age=REFRESH_TOKEN_EXPIRE_DAYS * 86400,
    )


def clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
    )
