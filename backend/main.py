"""
LangCall Backend — Full Indian Language Translation Call Server
---------------------------------------------------------------
REST:
  POST   /auth/firebase        — exchange a Firebase sign-in (email, Google, phone OTP) for a session
  POST   /auth/logout          — end every session of this account
  GET    /users/me             — own profile
  PUT    /users/me/profile     — update name / language / fcm_token
  DELETE /users/me             — delete the account and its data
  GET    /users/phone/{phone}  — is this number on LangCall? (public fields only)
  POST   /call/initiate        — start a call to someone by phone number
  GET    /call/pending         — incoming calls still ringing (polling fallback)
  POST   /call/answer/{id}     — mark call as answered
  GET    /wallet               — minutes left, packs for sale, recent changes
  POST   /wallet/google-play   — add the minutes of a Google Play purchase (checked with Google)
  POST   /wallet/test-credit   — development only: add minutes without paying
  GET    /health, /ready       — liveness / readiness (database reachable)
  Legacy (old app versions, off in production): POST /auth/register, /auth/login, PUT /auth/change-password

WebSocket (token in "Authorization: Bearer …"; ?token=… still accepted from old app versions):
  /ws/{room_id}   — translation call (audio ↔ audio)
  /notify         — incoming call notifications

Runs as ONE process: call rooms and notification sockets live in this process's memory.
Scale up (a bigger instance), not out, until rooms move to Redis pub/sub.
"""
import asyncio
import base64
import hashlib
import json
import logging
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

import config
import logging_setup

logging_setup.configure_logging()

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.concurrency import run_in_threadpool  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import db_migrate  # noqa: E402
import firebase_service  # noqa: E402
import models  # noqa: E402
import play_billing  # noqa: E402
import ratelimit  # noqa: E402
import schemas  # noqa: E402
import wallet  # noqa: E402
from auth import (create_token, get_current_user, user_from_token, websocket_token,  # noqa: E402
                  hash_password, verify_password, validate_password_strength,
                  MAX_LOGIN_ATTEMPTS, LOCKOUT_MINUTES, SUSPENDED_MESSAGE)
from database import SessionLocal, engine, get_db  # noqa: E402
from languages import AVAILABLE_LANGUAGES, COMING_SOON, LANGUAGES, is_available, is_valid, unavailable_message  # noqa: E402
from phone_utils import to_e164  # noqa: E402
from stt_service import transcribe_audio  # noqa: E402
from speech_http import warm_up  # noqa: E402
from translate_service import translate_text  # noqa: E402
from tts_service import synthesize_speech  # noqa: E402
from vad import UtteranceSegmenter  # noqa: E402

logger = logging.getLogger("langcall")
logging_setup.init_sentry()

if config.SECRET_KEY == config._DEV_SECRET:
    logger.warning("SECRET_KEY not set: using an insecure development key (fine on your computer only)")

db_migrate.upgrade_database()

ALLOW_LEGACY_PASSWORD_AUTH = config.ALLOW_LEGACY_PASSWORD_AUTH
MAX_BODY_BYTES = 64 * 1024          # no JSON request here is anywhere near this
CALL_STATUSES = {"completed", "missed", "timeout", "declined"}
DELETED_NAME = "Deleted user"

executor = ThreadPoolExecutor(max_workers=config.PIPELINE_WORKERS, thread_name_prefix="pipeline")

# room_id → {slot: ws, lang_slot: language, uid_slot: user id, limit_task: …}
rooms: Dict[str, dict] = {}
# user_id → notification WebSocket
notify_sockets: Dict[int, WebSocket] = {}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ───────────────────────── APP, MIDDLEWARE, ERRORS ─────────────────────────

async def _housekeeping():
    """Hourly: forget finished calls' ringing records, and log how busy the server is."""
    while True:
        try:
            removed = await run_in_threadpool(_delete_old_pending_calls)
            logger.info(f"Stats: {len(rooms)} active call room(s), {len(notify_sockets)} app(s) connected"
                        + (f"; removed {removed} old call record(s)" if removed else ""))
        except Exception as e:
            logger.warning(f"Housekeeping failed ({type(e).__name__}: {e})")
        await asyncio.sleep(3600)


def _delete_old_pending_calls() -> int:
    cutoff = utcnow() - timedelta(days=2)   # long after any call could still be going on
    with SessionLocal() as db:
        n = db.query(models.PendingCall).filter(models.PendingCall.created_at < cutoff).delete(
            synchronize_session=False)
        db.commit()
        return n


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(_housekeeping())
    logger.info(f"LangCall API started: env={config.APP_ENV}, database={engine.dialect.name}, "
                f"rate limits={ratelimit.limiter.backend}, legacy password login="
                f"{'on' if ALLOW_LEGACY_PASSWORD_AUTH else 'off'}, minutes="
                f"{'on' if config.BILLING_ENABLED else 'off (calls are free)'}, Google Play purchases="
                f"{'on' if config.GOOGLE_PLAY_SERVICE_ACCOUNT else 'NOT SET UP (nobody can buy minutes)'}"
                + (", test top-ups=on" if config.WALLET_TEST_CREDITS else ""))
    try:
        yield
    finally:
        task.cancel()
        executor.shutdown(wait=False, cancel_futures=True)


app = FastAPI(
    title="LangCall API", version="2.1.0", lifespan=lifespan,
    # The API explorer lists every endpoint: handy locally, needless attack surface in production
    docs_url="/docs" if config.ENABLE_DOCS else None,
    redoc_url=None,
    openapi_url="/openapi.json" if config.ENABLE_DOCS else None,
)
if config.CORS_ORIGINS:   # the Android app needs no CORS; only a future website would
    app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS,
                       allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Authorization", "Content-Type"])


@app.middleware("http")
async def harden_responses(request: Request, call_next):
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_BODY_BYTES:
        return JSONResponse({"detail": "Request too large"}, status_code=413)
    started = time.monotonic()
    response = await call_next(request)
    elapsed = time.monotonic() - started
    if elapsed > 2:
        logger.warning(f"Slow request: {request.method} {request.url.path} took {elapsed:.1f}s")
    h = response.headers
    h.setdefault("Cache-Control", "no-store")          # responses carry personal data and tokens
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "no-referrer")
    if config.IS_PRODUCTION:
        h.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response


@app.exception_handler(OperationalError)
async def database_unavailable(request: Request, exc: OperationalError):
    logger.error(f"Database unavailable during {request.method} {request.url.path}: {exc.orig!r}")
    return JSONResponse({"detail": "LangCall is busy right now. Please try again in a moment."},
                        status_code=503, headers={"Retry-After": "5"})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    logger.exception(f"Unhandled error during {request.method} {request.url.path}")
    return JSONResponse({"detail": "Something went wrong on our side. Please try again."}, status_code=500)


# ───────────────────────── HELPERS ─────────────────────────

def normalize_phone(raw: str) -> str:
    """Return the number in E.164 (+919876543210). Raises 400 on bad input."""
    e164 = to_e164(raw)
    if not e164:
        raise HTTPException(400, "Invalid phone number. Use a 10-digit Indian mobile number "
                                 "or the full number with country code, e.g. +919876543210")
    return e164


def require_legacy_auth():
    if not ALLOW_LEGACY_PASSWORD_AUTH:
        raise HTTPException(410, "Please update the app: sign in with email, Google or mobile number.")


def make_room_id() -> str:
    """Unguessable room id. Who may join is checked against pending_calls, not the name."""
    return f"call_{secrets.token_hex(12)}"


def is_blocked(db: Session, blocker_id: int, phone: Optional[str]) -> bool:
    return bool(phone) and db.query(models.BlockedUser).filter(
        models.BlockedUser.blocker_id == blocker_id,
        models.BlockedUser.blocked_phone == phone,
    ).first() is not None


async def push_notification(user_id: int, payload: dict):
    ws = notify_sockets.get(user_id)
    if ws:
        try:
            await ws.send_text(json.dumps(payload))
        except Exception:
            if notify_sockets.get(user_id) is ws:
                notify_sockets.pop(user_id, None)


# ───────────────────────── AUTH ─────────────────────────

@app.post("/auth/register", response_model=schemas.TokenResponse, status_code=201,
          dependencies=[ratelimit.per_ip("legacy_auth", 20, 60)])
def register(payload: schemas.UserRegister, db: Session = Depends(get_db)):
    """Legacy email+password registration (old app versions). New app uses POST /auth/firebase."""
    require_legacy_auth()
    # Server-side validation (cannot be bypassed by skipping the app)
    validate_password_strength(payload.password)
    if not is_available(payload.preferred_language):
        raise HTTPException(400, unavailable_message(payload.preferred_language))

    email = payload.email.strip().lower()
    if db.query(models.User).filter(models.User.email == email).first():
        raise HTTPException(400, "Email already registered")

    phone = None
    if payload.phone:
        phone = normalize_phone(payload.phone)
        if db.query(models.User).filter(models.User.phone == phone).first():
            raise HTTPException(400, "Phone number already registered")

    user = models.User(
        name=payload.name.strip(),
        email=email,
        phone=phone,
        password_hash=hash_password(payload.password),
        preferred_language=payload.preferred_language,
        token_version=0,
        failed_login_attempts=0,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    logger.info(f"New legacy user registered: id={user.id}")
    return schemas.TokenResponse(
        access_token=create_token(user.id, user.token_version),
        user=schemas.UserResponse.model_validate(user),
    )


@app.post("/auth/login", response_model=schemas.TokenResponse,
          dependencies=[ratelimit.per_ip("legacy_auth", 20, 60)])
def login(payload: schemas.UserLogin, db: Session = Depends(get_db)):
    """Legacy email+password login (old app versions). New app uses POST /auth/firebase."""
    require_legacy_auth()
    email = payload.email.strip().lower()
    user = db.query(models.User).filter(models.User.email == email).first()
    if user and not user.password_hash:
        raise HTTPException(400, "This account signs in with Google, mobile OTP or the new email login. "
                                 "Please update the app.")
    if user and user.disabled_at is not None:
        raise HTTPException(403, SUSPENDED_MESSAGE)

    # ── Account lockout check ────────────────────────────────────────────────
    if user and user.locked_until:
        if utcnow() < user.locked_until.replace(tzinfo=timezone.utc):
            mins_left = int((user.locked_until.replace(tzinfo=timezone.utc) - utcnow()).total_seconds() / 60) + 1
            raise HTTPException(429, f"Too many failed attempts. Account locked for {mins_left} more minute(s).")
        user.failed_login_attempts = 0
        user.locked_until = None
        db.commit()

    # ── Credential check ─────────────────────────────────────────────────────
    if not user or not verify_password(payload.password, user.password_hash):
        if user:
            attempts = (user.failed_login_attempts or 0) + 1
            user.failed_login_attempts = attempts
            if attempts >= MAX_LOGIN_ATTEMPTS:
                user.locked_until = utcnow() + timedelta(minutes=LOCKOUT_MINUTES)
                user.failed_login_attempts = 0
                db.commit()
                raise HTTPException(429, f"Too many failed attempts. Account locked for {LOCKOUT_MINUTES} minutes.")
            db.commit()
            remaining = MAX_LOGIN_ATTEMPTS - attempts
            raise HTTPException(401, f"Incorrect password. {remaining} attempt(s) remaining before lockout.")
        raise HTTPException(401, "No account found with that email address.")

    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()
    db.refresh(user)
    logger.info(f"Legacy login: user id={user.id}")
    return schemas.TokenResponse(
        access_token=create_token(user.id, user.token_version or 0),
        user=schemas.UserResponse.model_validate(user),
    )


@app.post("/auth/firebase", response_model=schemas.FirebaseLoginResponse,
          dependencies=[ratelimit.per_ip("firebase_login", 60, 60)])
def firebase_login(payload: schemas.FirebaseLoginRequest, db: Session = Depends(get_db)):
    """Exchange a Firebase ID token (email, Google or phone-OTP sign-in) for a LangCall session.

    Also used to attach a mobile number: after the app verifies a number with OTP and links it
    to the signed-in Firebase user, it calls this again and the verified number is saved.
    The app also calls this whenever its LangCall session expires (it keeps the Firebase sign-in).
    """
    try:
        ident = firebase_service.verify_id_token(payload.id_token)
    except firebase_service.FirebaseNotConfigured:
        raise HTTPException(503, "Sign-in is not configured on the server yet (FIREBASE_PROJECT_ID).")
    except firebase_service.InvalidFirebaseToken as e:
        logger.info(f"Rejected Firebase token: {e}")
        raise HTTPException(401, "Sign-in expired or invalid. Please sign in again.")

    # Email+password sign-ups must prove they own the address before using LangCall,
    # otherwise anyone could register with someone else's email.
    if ident.provider == "password" and not ident.email_verified:
        raise HTTPException(403, "Please verify your email first — open the link we emailed you, then sign in.")

    email = ident.email.strip().lower() if (ident.email and ident.email_verified) else None
    user = db.query(models.User).filter(models.User.firebase_uid == ident.uid).first()
    is_new = False

    def _link_existing(existing: models.User):
        """Attach this Firebase identity to an existing account and close the old password door."""
        if existing.firebase_uid and existing.firebase_uid != ident.uid:
            raise HTTPException(409, "This account is already linked to a different sign-in. "
                                     "Please sign in the way you did before.")
        existing.firebase_uid = ident.uid
        if existing.password_hash:          # legacy account migrating to Firebase
            existing.password_hash = None
            existing.token_version = (existing.token_version or 0) + 1   # log out old sessions
            existing.auth_provider = ident.provider
            logger.info(f"Legacy account {existing.id} linked to Firebase ({ident.provider})")
        return existing

    if user is None and email:
        existing = db.query(models.User).filter(models.User.email == email).first()
        if existing:
            user = _link_existing(existing)
    if user is None and ident.phone:
        existing = db.query(models.User).filter(models.User.phone == ident.phone).first()
        if existing and (existing.firebase_uid is None):
            user = _link_existing(existing)

    if user is not None and user.disabled_at is not None:
        raise HTTPException(403, SUSPENDED_MESSAGE)

    if user is None:
        language = payload.preferred_language if (payload.preferred_language and is_available(payload.preferred_language)) else None
        name = (payload.name or ident.name or "").strip()[:60]
        user = models.User(
            name=name or "LangCall user",
            email=email,
            firebase_uid=ident.uid,
            auth_provider=ident.provider,
            password_hash=None,
            preferred_language=language or "hindi",
            token_version=0,
            failed_login_attempts=0,
            phone_verified=False,
        )
        db.add(user)
        is_new = True

    # Keep a verified email if we didn't have one yet
    if email and not user.email:
        if not db.query(models.User).filter(models.User.email == email, models.User.id != user.id).first():
            user.email = email

    # A number proven by SMS OTP always wins: if anyone else holds it (unverified claim,
    # or a recycled number) it is taken away from them.
    if ident.phone and (user.phone != ident.phone or not user.phone_verified):
        for other in db.query(models.User).filter(models.User.phone == ident.phone,
                                                  models.User.id != user.id).all():
            logger.info(f"Phone {ident.phone[:4]}… moved from user {other.id} to verified owner")
            other.phone = None
            other.phone_verified = False
        db.flush()
        user.phone = ident.phone
        user.phone_verified = True

    db.commit()
    db.refresh(user)
    wallet.give_free_minutes(db, user)
    logger.info(f"Firebase login: user id={user.id} provider={ident.provider} new={is_new}")
    return schemas.FirebaseLoginResponse(
        access_token=create_token(user.id, user.token_version or 0),
        user=schemas.UserResponse.model_validate(user),
        is_new_user=is_new,
        needs_profile=is_new and not (payload.name and payload.preferred_language),
        needs_phone=not user.phone_verified,
    )


@app.post("/auth/logout")
def logout(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Invalidates the current token by bumping token_version. All existing tokens for this user stop working."""
    current_user.token_version = (current_user.token_version or 0) + 1
    db.commit()
    logger.info(f"Logout: user id={current_user.id}, new token_version={current_user.token_version}")
    return {"status": "logged out"}


# ───────────────────────── CHANGE PASSWORD (legacy) ──────────────

@app.put("/auth/change-password", dependencies=[ratelimit.per_ip("legacy_auth", 20, 60)])
def change_password(
    payload: schemas.ChangePasswordRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_legacy_auth()
    if not current_user.password_hash:
        # Firebase accounts change their password through Firebase ("Forgot password" email)
        raise HTTPException(400, "Your password is managed by your sign-in provider. "
                                 "Use 'Forgot password' on the login screen to change it.")
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    current_user.password_hash = hash_password(payload.new_password)
    # Bump token_version so all other sessions are logged out
    current_user.token_version = (current_user.token_version or 0) + 1
    db.commit()
    db.refresh(current_user)
    return {
        "status": "password changed",
        "new_token": create_token(current_user.id, current_user.token_version),
    }


# ───────────────────────── USER ─────────────────────────

@app.get("/users/me", response_model=schemas.UserResponse)
def get_me(current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    wallet.give_free_minutes(db, current_user)   # accounts from before minutes existed get them too
    return current_user


@app.put("/users/me/profile", response_model=schemas.UserResponse,
         dependencies=[ratelimit.per_user("profile", 30, 60)])
def update_profile(
    payload: schemas.UpdateProfileRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.preferred_language and not is_available(payload.preferred_language):
        raise HTTPException(400, unavailable_message(payload.preferred_language))
    if payload.preferred_language:
        current_user.preferred_language = payload.preferred_language
    if payload.name is not None:
        name = payload.name.strip()
        if not (2 <= len(name) <= 60):
            raise HTTPException(400, "Name must be 2-60 characters")
        current_user.name = name
    if payload.phone:
        if current_user.auth_provider != "legacy":
            # Calls are routed by phone number, so a number must be proven with an SMS OTP
            raise HTTPException(400, "To add or change your mobile number, verify it with the OTP we send you.")
        # Old app versions (no OTP support yet) may still set an unverified number
        clean_phone = normalize_phone(payload.phone)
        existing = db.query(models.User).filter(models.User.phone == clean_phone).first()
        if existing and existing.id != current_user.id:
            raise HTTPException(400, "Phone already in use")
        current_user.phone = clean_phone
        current_user.phone_verified = False
    if payload.fcm_token:
        current_user.fcm_token = payload.fcm_token
    db.commit()
    db.refresh(current_user)
    return current_user


@app.delete("/users/me", status_code=204, dependencies=[ratelimit.per_user("delete_account", 5, 3600)])
def delete_account(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete the account and everything about it (required by Google Play and India's DPDP Act).

    The other person's call history keeps the call itself (it is their record too), with this
    account's name replaced by "Deleted user". The Firebase sign-in is deleted by the app.
    """
    uid = current_user.id
    db.query(models.BlockedUser).filter(models.BlockedUser.blocker_id == uid).delete(synchronize_session=False)
    # Unused minutes go with the account. The number stays in free_minutes_claims (as a hash) so
    # signing up again doesn't give another free batch.
    db.query(models.WalletEntry).filter(models.WalletEntry.user_id == uid).delete(synchronize_session=False)
    db.query(models.PendingCall).filter(
        (models.PendingCall.caller_id == uid) | (models.PendingCall.callee_id == uid)
    ).delete(synchronize_session=False)
    db.query(models.CallRecord).filter(models.CallRecord.caller_id == uid).update(
        {"caller_id": 0, "caller_name": DELETED_NAME}, synchronize_session=False)
    db.query(models.CallRecord).filter(models.CallRecord.callee_id == uid).update(
        {"callee_id": 0, "callee_name": DELETED_NAME}, synchronize_session=False)
    db.delete(current_user)
    db.commit()
    logger.info(f"Account deleted: user id={uid}")
    return Response(status_code=204)


@app.get("/users/phone/{phone}", response_model=schemas.PublicUserResponse,
         dependencies=[ratelimit.per_user("lookup", 20, 60), ratelimit.per_user("lookup_day", 300, 86400)])
def find_by_phone(
    phone: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Only what a caller needs (id, name, language): never someone else's email or number.
    Rate-limited so nobody can scan phone numbers to find out who uses LangCall."""
    user = db.query(models.User).filter(models.User.phone == normalize_phone(phone)).first()
    if not user or user.disabled_at is not None or is_blocked(db, user.id, current_user.phone):
        raise HTTPException(404, "No LangCall user found with that phone number")
    return user


# ───────────────────────── BLOCK USER ─────────────────────────

@app.post("/users/block/{phone}", dependencies=[ratelimit.per_user("block", 30, 60)])
def block_user(
    phone: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    clean = normalize_phone(phone)
    if is_blocked(db, current_user.id, clean):
        return {"status": "already blocked"}
    db.add(models.BlockedUser(blocker_id=current_user.id, blocked_phone=clean))
    db.commit()
    return {"status": "blocked"}


@app.delete("/users/block/{phone}", dependencies=[ratelimit.per_user("block", 30, 60)])
def unblock_user(
    phone: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    clean = normalize_phone(phone)
    db.query(models.BlockedUser).filter(
        models.BlockedUser.blocker_id == current_user.id,
        models.BlockedUser.blocked_phone == clean,
    ).delete()
    db.commit()
    return {"status": "unblocked"}


@app.get("/users/blocked")
def get_blocked(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = db.query(models.BlockedUser).filter(models.BlockedUser.blocker_id == current_user.id).all()
    return {"blocked": [r.blocked_phone for r in rows]}


@app.get("/languages")
def get_languages():
    return {
        "languages": {k: LANGUAGES[k]["label"] for k in AVAILABLE_LANGUAGES},
        "coming_soon": {k: LANGUAGES[k]["label"] for k in LANGUAGES if k in COMING_SOON},
    }


# ───────────────────────── CALL ─────────────────────────

@app.post("/call/initiate", response_model=schemas.CallResponse,
          dependencies=[ratelimit.per_user("call", 6, 60), ratelimit.per_user("call_day", 300, 86400)])
async def initiate_call(
    payload: schemas.InitiateCallRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not is_available(payload.caller_language):
        raise HTTPException(400, unavailable_message(payload.caller_language))
    callee_phone = normalize_phone(payload.callee_phone)

    def _create_call() -> dict:
        # Database work runs off the event loop, so live calls never stall behind it
        if not current_user.phone:
            # People are blocked by number: someone without one couldn't be blocked
            raise HTTPException(400, "Verify your mobile number before making calls.")
        callee = db.query(models.User).filter(models.User.phone == callee_phone).first()
        if (not callee or callee.disabled_at is not None
                or is_blocked(db, callee.id, current_user.phone)):   # blocked looks the same as unknown
            raise HTTPException(404, "No LangCall user found with that phone number")
        if callee.id == current_user.id:
            raise HTTPException(400, "You cannot call yourself")
        if config.BILLING_ENABLED:
            wallet.give_free_minutes(db, current_user)
            if (current_user.balance_seconds or 0) <= 0:
                # 402 tells the app to offer minute packs
                raise HTTPException(402, "You've used all your minutes. Buy more to make calls "
                                         "(answering calls is always free).")
        pending = models.PendingCall(
            room_id=make_room_id(),
            caller_id=current_user.id,
            caller_name=current_user.name,
            caller_language=payload.caller_language,
            callee_id=callee.id,
        )
        db.add(pending)
        db.commit()
        db.refresh(pending)
        return {"call_id": pending.id, "room_id": pending.room_id, "callee_id": callee.id,
                "callee_name": callee.name, "callee_language": callee.preferred_language,
                "from_name": current_user.name, "from_phone": current_user.phone or ""}

    call = await run_in_threadpool(_create_call)

    # Push real-time notification to callee via notify WebSocket
    await push_notification(call["callee_id"], {
        "type": "incoming_call",
        "call_id": call["call_id"],
        "room_id": call["room_id"],
        "from_name": call["from_name"],
        "from_language": payload.caller_language,
        "from_phone": call["from_phone"],
    })

    return schemas.CallResponse(
        room_id=call["room_id"],
        callee_name=call["callee_name"],
        callee_language=call["callee_language"],
        message=f"Calling {call['callee_name']}…",
    )


@app.get("/call/pending", dependencies=[ratelimit.per_user("pending", 60, 60)])
def get_pending_calls(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Polling fallback — incoming calls that are still ringing."""
    since = utcnow() - timedelta(seconds=config.ANSWER_WINDOW_SECONDS)
    calls = (
        db.query(models.PendingCall)
        .filter(models.PendingCall.callee_id == current_user.id,
                models.PendingCall.answered == False,  # noqa: E712
                models.PendingCall.ended_at.is_(None),
                models.PendingCall.created_at >= since)
        .order_by(models.PendingCall.created_at.desc())
        .limit(5)
        .all()
    )
    return {"calls": [
        {"call_id": c.id, "room_id": c.room_id,
         "from_name": c.caller_name, "from_language": c.caller_language}
        for c in calls
    ]}


@app.post("/call/record", dependencies=[ratelimit.per_user("record", 30, 60)])
def save_call_record(
    payload: schemas.CallRecordRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Called by the client when a call ends to log it in history."""
    # Only someone who was actually on this call may log it, and only with its real participants
    call = db.query(models.PendingCall).filter(models.PendingCall.room_id == payload.room_id).first()
    if (not call or current_user.id not in (call.caller_id, call.callee_id)
            or {payload.caller_id, payload.callee_id} != {call.caller_id, call.callee_id}):
        raise HTTPException(403, "You can only save calls you took part in")
    if db.query(models.CallRecord).filter(models.CallRecord.room_id == payload.room_id).first():
        return {"status": "already saved"}   # both sides report the same call
    # Names and languages come from our own records, not from what the app sends
    callee = db.query(models.User).filter(models.User.id == call.callee_id).first()
    callee_language = payload.callee_language if is_valid(payload.callee_language) else (
        callee.preferred_language if callee else "hindi")
    record = models.CallRecord(
        room_id=call.room_id,
        caller_id=call.caller_id,
        callee_id=call.callee_id,
        caller_name=call.caller_name,
        callee_name=callee.name if callee else payload.callee_name[:60],
        caller_language=call.caller_language,
        callee_language=callee_language,
        duration_seconds=max(0, min(payload.duration_seconds, config.MAX_CALL_MINUTES * 60 + 120)),
        status=payload.status if payload.status in CALL_STATUSES else "completed",
        ended_at=utcnow(),
    )
    db.add(record)
    db.commit()
    return {"status": "saved"}


@app.get("/call/history", dependencies=[ratelimit.per_user("history", 30, 60)])
def get_call_history(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return the last 50 calls the current user was part of."""
    records = (
        db.query(models.CallRecord)
        .filter((models.CallRecord.caller_id == current_user.id) |
                (models.CallRecord.callee_id == current_user.id))
        .order_by(models.CallRecord.started_at.desc())
        .limit(50)
        .all()
    )
    other_ids = {r.callee_id if r.caller_id == current_user.id else r.caller_id for r in records}
    phones = {u.id: u.phone for u in db.query(models.User).filter(models.User.id.in_(other_ids)).all()} \
        if other_ids else {}
    result = []
    for r in records:
        is_caller = r.caller_id == current_user.id
        other_id = r.callee_id if is_caller else r.caller_id
        result.append({
            "id": r.id,
            "room_id": r.room_id,
            "other_name": r.callee_name if is_caller else r.caller_name,
            "other_language": r.callee_language if is_caller else r.caller_language,
            "my_language": r.caller_language if is_caller else r.callee_language,
            "direction": "outgoing" if is_caller else "incoming",
            "duration_seconds": r.duration_seconds,
            "status": r.status or "completed",
            "started_at": r.started_at.isoformat() if r.started_at else "",
            "other_phone": phones.get(other_id),
        })
    return {"history": result}


@app.post("/call/answer/{call_id}", dependencies=[ratelimit.per_user("answer", 30, 60)])
def answer_call(
    call_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    call = db.query(models.PendingCall).filter(
        models.PendingCall.id == call_id,
        models.PendingCall.callee_id == current_user.id,
    ).first()
    if not call:
        raise HTTPException(404, "Call not found")
    created = call.created_at.replace(tzinfo=timezone.utc) if call.created_at.tzinfo is None else call.created_at
    if call.ended_at is not None or utcnow() - created > timedelta(seconds=config.ANSWER_WINDOW_SECONDS):
        raise HTTPException(410, "This call has ended.")
    call.answered = True
    db.commit()
    return {"room_id": call.room_id, "caller_language": call.caller_language}


@app.post("/call/decline/{call_id}", status_code=204, dependencies=[ratelimit.per_user("decline", 30, 60)])
async def decline_call(
    call_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The callee pressed Decline: the caller is told at once instead of ringing out."""
    def _decline():
        call = db.query(models.PendingCall).filter(
            models.PendingCall.id == call_id,
            models.PendingCall.callee_id == current_user.id,
        ).first()
        if not call:
            raise HTTPException(404, "Call not found")
        if call.answered or call.ended_at is not None:
            return None
        call.ended_at = utcnow()
        db.commit()
        return call.room_id

    room_id = await run_in_threadpool(_decline)
    if room_id:
        logger.info(f"Room {room_id}: declined by the callee")
        await _send(rooms.get(room_id, {}).get("user_a"),
                    {"type": "call_declined", "msg": f"{current_user.name} can't take your call right now"})
    return Response(status_code=204)


def _stop_ringing(room_id: str) -> Optional[dict]:
    """Marks an unanswered call as over. Returns who to tell (the callee), or None if it was
    already answered or over. Runs in a thread."""
    with SessionLocal() as db:
        call = db.query(models.PendingCall).filter(models.PendingCall.room_id == room_id).first()
        if not call or call.answered or call.ended_at is not None:
            return None
        call.ended_at = utcnow()
        db.commit()
        return {"callee_id": call.callee_id, "call_id": call.id}


async def _caller_gave_up(room_id: str, reason: str):
    """The caller hung up, or nobody answered: the callee's phone stops ringing."""
    stopped = await run_in_threadpool(_stop_ringing, room_id)
    if stopped:
        logger.info(f"Room {room_id}: stopped ringing ({reason})")
        await push_notification(stopped["callee_id"], {"type": "call_cancelled", "call_id": stopped["call_id"],
                                                       "room_id": room_id, "reason": reason})


# ───────────────────────── MINUTES ─────────────────────────

def _wallet_view(db: Session, user: models.User) -> dict:
    return {
        "balance_seconds": max(user.balance_seconds or 0, 0),
        "billing_enabled": config.BILLING_ENABLED,
        "free_minutes": config.FREE_MINUTES,
        "packs": [{"product_id": product, "minutes": minutes} for product, minutes in config.MINUTE_PACKS.items()],
        "purchases_enabled": bool(config.GOOGLE_PLAY_SERVICE_ACCOUNT),
        "test_credits": config.WALLET_TEST_CREDITS,
        # The app hands this to Google Play with each purchase; it must come back on the purchase
        "play_account_id": wallet.play_account_id(user.id),
        "history": wallet.history(db, user.id),
    }


@app.get("/wallet", dependencies=[ratelimit.per_user("wallet", 60, 60)])
def get_wallet(current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    wallet.give_free_minutes(db, current_user)
    return _wallet_view(db, current_user)


@app.post("/wallet/google-play", dependencies=[ratelimit.per_user("purchase", 20, 60)])
def add_play_purchase(
    payload: schemas.PlayPurchaseRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Adds the minutes of a Google Play purchase once Google confirms it was paid for, by this
    account. Sending the same purchase again is safe (the app does, if it closed before hearing
    back): it only ever counts once. 202 = still being paid (pending); nothing added yet."""
    wallet.give_free_minutes(db, current_user)
    minutes = config.MINUTE_PACKS.get(payload.product_id)
    if minutes is None:
        raise HTTPException(400, "That minute pack isn't on sale any more.")
    ref = "gp:" + hashlib.sha256(payload.purchase_token.encode()).hexdigest()
    done = db.query(models.WalletEntry).filter(models.WalletEntry.kind == "purchase",
                                               models.WalletEntry.ref == ref).first()
    if done is not None:
        if done.user_id != current_user.id:
            raise HTTPException(409, "This purchase has already been used.")
        play_billing.consume(payload.product_id, payload.purchase_token)   # in case that failed last time
        return {**_wallet_view(db, current_user), "added_seconds": 0, "already_added": True}
    try:
        purchase = play_billing.verify(payload.product_id, payload.purchase_token,
                                       wallet.play_account_id(current_user.id))
    except play_billing.NotConfigured:
        raise HTTPException(503, "Buying minutes isn't set up on the server yet. Your payment is safe: "
                                 "the minutes will be added once it is.")
    except play_billing.Unavailable:
        raise HTTPException(503, "Couldn't confirm the payment with Google Play just now. It's safe: "
                                 "open Minutes again in a little while and they'll be added.",
                            headers={"Retry-After": "30"})
    except play_billing.Pending:
        return JSONResponse({"pending": True, "detail": "Your payment is still going through. The minutes "
                                                        "will be added as soon as it completes."},
                            status_code=202)
    except play_billing.Rejected as e:
        raise HTTPException(400, str(e))

    total = minutes * purchase.quantity
    label = f"Bought {total} minutes" + (" (test purchase)" if purchase.test else "")
    added = wallet.credit(db, current_user, "purchase", total * 60, label, ref=ref)
    play_billing.consume(payload.product_id, payload.purchase_token)
    if added:
        logger.info(f"Purchase: user {current_user.id} +{total} min, {payload.product_id}"
                    f"{' (test)' if purchase.test else ''}, order {purchase.order_id}")
    return {**_wallet_view(db, current_user), "added_seconds": total * 60 if added else 0,
            "already_added": not added}


@app.post("/wallet/test-credit", dependencies=[ratelimit.per_user("test_credit", 10, 60)])
def add_test_minutes(
    payload: schemas.TestCreditRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Development only (WALLET_TEST_CREDITS; the server refuses to start with it in production):
    adds minutes without paying, to try calls and the Minutes screen without Google Play."""
    if not config.WALLET_TEST_CREDITS:
        raise HTTPException(404, "Not Found")
    wallet.give_free_minutes(db, current_user)
    wallet.credit(db, current_user, "test", payload.minutes * 60, f"{payload.minutes} test minutes")
    return _wallet_view(db, current_user)


# ───────────────────────── WEBSOCKET AUTH ─────────────────────────

def _ws_allowed(websocket: WebSocket, name: str, user_id: Optional[int]) -> bool:
    """Connection-attempt limits: per IP before sign-in is known, per user after."""
    allowed, _ = ratelimit.limiter.hit(f"{name}:ip:{ratelimit.client_ip(websocket)}", 240, 60)
    if allowed and user_id is not None:
        allowed, _ = ratelimit.limiter.hit(f"{name}:user:{user_id}", 30, 60)
    return allowed


def _ws_user(token: Optional[str], room_id: Optional[str] = None):
    """(user_id, preferred_language, may_join_room) for a WebSocket token. Runs in a thread."""
    with SessionLocal() as db:
        user = user_from_token(token, db)
        if user is None:
            return None, None, False
        if room_id is None:
            return user.id, user.preferred_language, True
        # Only the caller and callee of this call may enter its room, and only while it can still be going on
        since = utcnow() - timedelta(minutes=config.MAX_CALL_MINUTES + 10)
        participant = db.query(models.PendingCall).filter(
            models.PendingCall.room_id == room_id,
            (models.PendingCall.caller_id == user.id) | (models.PendingCall.callee_id == user.id),
            models.PendingCall.created_at >= since,
        ).first() is not None
        return user.id, user.preferred_language, participant


# ───────────────────────── NOTIFY WEBSOCKET ─────────────────────────

@app.websocket("/notify")
async def notify_ws(
    websocket: WebSocket,
    token: Optional[str] = Query(default=None),
):
    """Persistent connection for incoming call notifications (no room needed)."""
    user_id, _, _ = await run_in_threadpool(_ws_user, websocket_token(websocket.headers, token))
    if user_id is None:   # bad, expired, or revoked (logged-out) token
        await websocket.close(code=4001)
        return
    if not _ws_allowed(websocket, "ws_notify", user_id):
        await websocket.close(code=4029)
        return

    await websocket.accept()
    previous = notify_sockets.get(user_id)
    notify_sockets[user_id] = websocket
    if previous is not None and previous is not websocket:
        try:
            # The app reconnected (or the account signed in elsewhere): drop the old connection.
            # 4000 tells that app not to reconnect, so two phones don't take turns kicking each other off.
            await previous.close(code=4000)
        except Exception:
            pass
    logger.info(f"Notify socket connected: user {user_id}")

    try:
        while True:
            # Keep alive — client sends pings, server echoes
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.info(f"Notify socket for user {user_id} ended ({type(e).__name__})")
    finally:
        # Only remove it if it is still ours: after a reconnect the new socket is registered
        if notify_sockets.get(user_id) is websocket:
            notify_sockets.pop(user_id, None)
        logger.info(f"Notify socket disconnected: user {user_id}")


# ───────────────────────── CALL WEBSOCKET ─────────────────────────

def opposite_language(room: dict, slot: str) -> str:
    other = "user_b" if slot == "user_a" else "user_a"
    return room.get(f"lang_{other}", "hindi")


async def _send(ws: Optional[WebSocket], payload: dict):
    if ws is None:
        return
    try:
        await ws.send_text(json.dumps(payload))
    except Exception:
        pass   # that person just left; nothing to do


async def run_pipeline(audio_bytes: bytes, speaker_lang: str, target_lang: str, target_ws: WebSocket,
                       speaker_ws: Optional[WebSocket] = None):
    """One finished sentence: speech → text → translated text → speech for the listener."""
    loop = asyncio.get_running_loop()
    t0 = time.monotonic()
    transcript = await loop.run_in_executor(executor, transcribe_audio, audio_bytes, speaker_lang)
    t_stt = time.monotonic()
    if not transcript:
        # Nothing recognisable (noise, or a word too short): let the speaker know it was missed
        await _send(speaker_ws, {"type": "you_said", "original": "", "translated": ""})
        return
    translated = await loop.run_in_executor(executor, translate_text, transcript, speaker_lang, target_lang)
    t_tr = time.monotonic()
    if translated is None:
        # Never read the untranslated sentence aloud in the listener's voice — show it instead
        await _send(target_ws, {"type": "audio", "original": transcript, "translated": "",
                                "audio_b64": "", "error": "translation_unavailable"})
        await _send(speaker_ws, {"type": "you_said", "original": transcript, "translated": ""})
        logger.info(f"[PIPELINE] {speaker_lang}→{target_lang} {len(audio_bytes) / 32000:.1f}s audio: "
                    f"stt {t_stt - t0:.2f}s, translation failed")
        return
    # The words go out first: the listener reads them while the voice is being made, and the
    # speaker sees at once what was understood
    await _send(target_ws, {"type": "caption", "original": transcript, "translated": translated})
    await _send(speaker_ws, {"type": "you_said", "original": transcript, "translated": translated})
    audio_out = await loop.run_in_executor(executor, synthesize_speech, translated, target_lang)
    logger.info(
        f"[PIPELINE] {speaker_lang}→{target_lang} {len(audio_bytes) / 32000:.1f}s audio: "
        f"stt {t_stt - t0:.2f}s, translate {t_tr - t_stt:.2f}s, tts {time.monotonic() - t_tr:.2f}s"
    )
    await _send(target_ws, {
        "type": "audio",
        "original": transcript,
        "translated": translated,
        "audio_b64": base64.b64encode(audio_out).decode() if audio_out else "",
    })


async def _end_call(room_id: str, reason: str, messages: dict):
    """The server ends the call: each person is told why (messages: user id → text, "*" for
    anyone else), then disconnected."""
    room = rooms.get(room_id)
    if not room:
        return
    for slot in ("user_a", "user_b"):
        ws = room.get(slot)
        if ws is None:
            continue
        await _send(ws, {"type": "call_ended", "reason": reason,
                         "msg": messages.get(room.get(f"uid_{slot}"), messages["*"])})
        try:
            await ws.close(code=1000)
        except Exception:
            pass


def _call_payer(room_id: str) -> Optional[tuple]:
    """(caller's user id, caller's name, history label) for a call. Runs in a thread."""
    with SessionLocal() as db:
        call = db.query(models.PendingCall).filter(models.PendingCall.room_id == room_id).first()
        if call is None:
            return None
        callee = db.query(models.User).filter(models.User.id == call.callee_id).first()
        return call.caller_id, call.caller_name, f"Call to {callee.name if callee else 'someone'}"


def _both_connected(room: dict) -> bool:
    return room.get("user_a") is not None and room.get("user_b") is not None


def _time_left(seconds: int) -> str:
    return "1 minute" if seconds >= 50 else f"{seconds} seconds"


async def _run_call(room_id: str):
    """Runs from the moment both people are connected until the call is over.

    The caller pays for every second both are connected (wallet.CallMeter counts them; they are
    taken off every BILLING_TICK_SECONDS, so a server restart loses at most that much). The call
    ends when the caller's minutes run out, with a warning a minute before, or at MAX_CALL_MINUTES
    so one forgotten call can't run up speech-service costs.
    """
    started = time.monotonic()
    limit = config.MAX_CALL_MINUTES * 60
    meter = None
    payer_name = ""
    if config.BILLING_ENABLED:
        payer = await run_in_threadpool(_call_payer, room_id)
        room = rooms.get(room_id)
        if payer is None or room is None:
            return
        payer_id, payer_name, label = payer
        meter = wallet.CallMeter(payer_id, label)
        meter.update(_both_connected(room))
        room["meter"] = meter     # the call's sockets keep it told who is connected
    warned = False
    while True:
        room = rooms.get(room_id)
        if room is None:
            return
        wait = float(config.BILLING_TICK_SECONDS)
        left = None
        if meter is not None:
            seconds = meter.take()
            try:
                left = await run_in_threadpool(wallet.charge_call, meter.payer_id, room_id, seconds, meter.label)
            except Exception as e:     # database unreachable for a moment: charge these next time
                meter.give_back(seconds)
                logger.error(f"Room {room_id}: couldn't charge the call ({type(e).__name__}: {e})")
            if rooms.get(room_id) is not room:
                return            # everyone left while that was being saved (their sockets settle the rest)
        if left is not None:
            if left <= 0:
                logger.info(f"Room {room_id}: the caller's minutes ran out")
                await _end_call(room_id, "out_of_minutes", {
                    meter.payer_id: "You've used all your minutes. Buy more to keep calling.",
                    "*": f"{payer_name}'s minutes ran out. Call them back to keep talking.",
                })
                return
            payer_ws = next((room.get(s) for s in ("user_a", "user_b") if room.get(f"uid_{s}") == meter.payer_id), None)
            await _send(payer_ws, {"type": "minutes", "seconds_left": left})
            if left <= config.LOW_BALANCE_SECONDS and not warned:
                warned = True
                await _send(payer_ws, {"type": "minutes_low", "seconds_left": left,
                                       "msg": f"{_time_left(left)} left. Buy more minutes to keep talking."})
            wait = min(wait, left)    # wake up just as they run out
        elapsed = time.monotonic() - started
        if elapsed >= limit:
            logger.info(f"Room {room_id}: reached the {config.MAX_CALL_MINUTES}-minute limit")
            await _end_call(room_id, "time_limit", {
                "*": f"Calls can last up to {config.MAX_CALL_MINUTES} minutes. Call again to keep talking."})
            return
        await asyncio.sleep(max(0.2, min(wait, limit - elapsed)))


@app.websocket("/ws/{room_id}")
async def ws_call(
    websocket: WebSocket,
    room_id: str,
    token: Optional[str] = Query(default=None),
):
    if len(room_id) > 64:
        await websocket.close(code=4003)
        return
    user_id, default_lang, is_participant = await run_in_threadpool(
        _ws_user, websocket_token(websocket.headers, token), room_id)
    if user_id is None:
        await websocket.close(code=4001)
        return
    if not is_participant:
        await websocket.close(code=4003)
        return
    if not _ws_allowed(websocket, "ws_call", user_id):
        await websocket.close(code=4029)
        return

    await websocket.accept()

    try:
        init_raw = await asyncio.wait_for(websocket.receive_text(), timeout=10)
        init = json.loads(init_raw)
        language = init.get("language") if is_available(init.get("language", "")) else default_lang
    except Exception:
        await websocket.close(code=4002)
        return

    if room_id not in rooms:
        rooms[room_id] = {}
    room = rooms[room_id]

    own_slot = next((s for s in ("user_a", "user_b") if room.get(f"uid_{s}") == user_id), None)
    if own_slot:
        # Same person reconnecting (network drop): take their seat back, drop the stale socket
        slot = own_slot
        stale = room.get(slot)
        if stale is not None:
            try:
                await stale.close()
            except Exception:
                pass
    elif "user_a" not in room:
        slot = "user_a"
    elif "user_b" not in room:
        slot = "user_b"
    else:
        await websocket.send_text(json.dumps({"type": "error", "msg": "Room is full"}))
        await websocket.close()
        return
    other_slot = "user_b" if slot == "user_a" else "user_a"

    room[slot] = websocket
    room[f"lang_{slot}"] = language
    room[f"uid_{slot}"] = user_id
    if room.get("meter") is not None:
        room["meter"].update(_both_connected(room))   # back after a network drop: the caller pays again
    logger.info(f"Room {room_id}: {slot} joined ({language})")
    await websocket.send_text(json.dumps({"type": "joined", "slot": slot, "language": language}))

    # "limit_task" also marks a call that connected (as opposed to one that only rang)
    if _both_connected(room) and "limit_task" not in room:
        room["limit_task"] = asyncio.create_task(_run_call(room_id))

    # Notify the other participant that their peer has arrived
    if slot == "user_b":
        await _send(room.get("user_a"), {"type": "peer_joined"})
    elif slot == "user_a" and not own_slot:
        # First user in room — tell them if nobody answers
        async def _timeout_watcher():
            await asyncio.sleep(config.RING_TIMEOUT_SECONDS)
            current_room = rooms.get(room_id, {})
            if "user_b" not in current_room and "user_a" in current_room and "limit_task" not in current_room:
                await _send(current_room["user_a"], {"type": "call_timeout", "msg": "No answer — call timed out"})
                await _caller_gave_up(room_id, "no_answer")
        asyncio.create_task(_timeout_watcher())

    # The phone streams audio continuously; translate whole sentences, one at a time and in
    # order, so the listener hears them in the order they were said
    segmenter = UtteranceSegmenter()
    sentences: asyncio.Queue = asyncio.Queue()

    async def _translate_in_order():
        while True:
            utterance = await sentences.get()
            current = rooms.get(room_id, {})
            other_ws: Optional[WebSocket] = current.get(other_slot)
            if other_ws is None:
                continue   # the other person left: nobody to translate for
            try:
                await run_pipeline(utterance, language, current.get(f"lang_{other_slot}", "hindi"),
                                   other_ws, speaker_ws=websocket)
            except Exception as e:
                logger.error(f"Room {room_id}: pipeline failed ({type(e).__name__}: {e})")

    worker = asyncio.create_task(_translate_in_order())
    hung_up = False

    try:
        while True:
            audio_bytes = await websocket.receive_bytes()
            room = rooms.get(room_id, {})
            other_ws: Optional[WebSocket] = room.get(other_slot)
            if other_ws is None:
                continue   # nobody to talk to yet (still ringing)
            was_speaking = segmenter.in_speech
            for utterance in segmenter.feed(audio_bytes):
                if sentences.qsize() < 20:   # a backlog this long means the services are down
                    sentences.put_nowait(utterance)
            if segmenter.in_speech and not was_speaking:
                # Tell the listener a sentence is on its way, so the pause doesn't feel dead
                await _send(other_ws, {"type": "peer_speaking"})
                asyncio.get_running_loop().run_in_executor(executor, warm_up)
    except WebSocketDisconnect as e:
        # 1000 = closed normally (End call), 1001 = app closed. Anything else is a network drop:
        # that person may reconnect within seconds, so the call stays up for the other side.
        hung_up = e.code in (1000, 1001)
        logger.info(f"Room {room_id}: {slot} disconnected (code {e.code})")
    except Exception as e:   # socket closed because the same user reconnected, etc.
        logger.info(f"Room {room_id}: {slot} connection ended ({type(e).__name__})")
    finally:
        worker.cancel()
        r = rooms.get(room_id)
        # Only clear the seat if it is still ours (a reconnect may have taken it over)
        if r is not None and r.get(slot) is websocket:
            for key in (slot, f"lang_{slot}", f"uid_{slot}"):
                r.pop(key, None)
            meter = r.get("meter")
            if meter is not None:
                meter.update(False)    # only one person left: the caller stops paying
            if hung_up:
                await _send(r.get(other_slot), {"type": "peer_left"})
                if slot == "user_a" and "limit_task" not in r:
                    # The caller gave up while it was still ringing (the two never connected)
                    await _caller_gave_up(room_id, "caller_hung_up")
            if not any(k in r for k in ("user_a", "user_b")):
                task = r.get("limit_task")
                if task is not None:
                    task.cancel()
                del rooms[room_id]
                if meter is not None:
                    owed = meter.take(everything=True)    # the seconds since the last charge
                    if owed:
                        await run_in_threadpool(wallet.charge_call, meter.payer_id, room_id, owed, meter.label)


# ───────────────────────── HEALTH ─────────────────────────

@app.get("/health")
def health():
    """Liveness: the process is up and answering."""
    return {"status": "ok"}


def _database_ok() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception as e:
        logger.error(f"Readiness: database unreachable ({type(e).__name__})")
        return False


@app.get("/ready")
async def ready():
    """Readiness: the database answers (Render waits for this before sending traffic to a deploy)."""
    db_ok = await run_in_threadpool(_database_ok)
    redis_ok = await run_in_threadpool(ratelimit.limiter.ping)
    body = {"status": "ok" if db_ok else "unavailable", "database": db_ok,
            "redis": "not configured" if redis_ok is None else redis_ok}
    return JSONResponse(body, status_code=200 if db_ok else 503)
