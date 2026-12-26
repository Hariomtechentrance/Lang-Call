from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
from jose import JWTError, jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

import config
import models
from database import get_db

SECRET_KEY = config.SECRET_KEY   # config refuses to start production without a strong one
ALGORITHM = "HS256"
TOKEN_EXPIRE_DAYS = 7           # the app silently gets a new one from Firebase when it expires
MAX_LOGIN_ATTEMPTS = 5          # lock after this many consecutive failures
LOCKOUT_MINUTES = 15            # how long an account stays locked

SUSPENDED_MESSAGE = "This account has been suspended. Contact LangCall support."

bearer_scheme = HTTPBearer()


# ── Password utilities ───────────────────────────────────────────────────────

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def validate_password_strength(password: str) -> None:
    """Raise HTTPException if the password doesn't meet minimum security requirements."""
    if len(password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters long")
    if not any(c.isdigit() for c in password):
        raise HTTPException(400, "Password must contain at least one number (0-9)")
    if not any(c.isalpha() for c in password):
        raise HTTPException(400, "Password must contain at least one letter")


# ── JWT utilities ────────────────────────────────────────────────────────────

def create_token(user_id: int, token_version: int) -> str:
    """Create a JWT that includes token_version so it can be server-side invalidated on logout."""
    now = datetime.now(timezone.utc)
    expire = now + timedelta(days=TOKEN_EXPIRE_DAYS)
    return jwt.encode(
        {
            "sub": str(user_id),
            "ver": token_version,   # logout bumps this; old tokens with lower ver are rejected
            "iat": int(now.timestamp()),
            "exp": expire,
        },
        SECRET_KEY,
        algorithm=ALGORITHM,
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> models.User:
    token = credentials.credentials
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = int(payload["sub"])
        token_ver = int(payload.get("ver", 0))
    except (JWTError, ValueError, KeyError):
        raise HTTPException(status_code=401, detail="Invalid or expired session. Please login again.")

    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="Account not found")

    # Token version check — any logout or password change bumps this, killing all older tokens
    if token_ver != (user.token_version or 0):
        raise HTTPException(status_code=401, detail="Session was revoked. Please login again.")
    if user.disabled_at is not None:
        raise HTTPException(status_code=403, detail=SUSPENDED_MESSAGE)

    return user


def user_from_token(token: Optional[str], db: Session) -> Optional[models.User]:
    """WebSocket auth: same checks as get_current_user (signature, expiry, account exists,
    token not revoked by logout / password change) but returns None instead of raising."""
    if not token:
        return None
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = int(payload["sub"])
        token_ver = int(payload.get("ver", 0))
    except Exception:
        return None
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user or token_ver != (user.token_version or 0) or user.disabled_at is not None:
        return None
    return user


def websocket_token(headers, query_token: Optional[str]) -> Optional[str]:
    """Current apps send "Authorization: Bearer …" with the WebSocket handshake. Older ones put
    ?token=… in the URL, where proxies and access logs can record it: still accepted for them."""
    auth_header = headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip() or None
    return query_token
