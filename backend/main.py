"""
LangCall Backend — Full Indian Language Translation Call Server
---------------------------------------------------------------
REST:
  POST /auth/register        — register with phone + language
  POST /auth/login           — login
  GET  /users/me             — get profile
  PUT  /users/me/profile     — update language / phone / fcm_token
  GET  /users/phone/{phone}  — find user by phone number
  POST /call/initiate        — start a call to someone by phone number
  GET  /call/pending         — check for incoming calls (polling fallback)
  POST /call/answer/{id}     — mark call as answered

WebSocket:
  /ws/{room_id}?token=…     — translation call (audio ↔ audio)
  /notify?token=…            — receive incoming call notifications
"""
import asyncio
import base64
import json
import logging
import os
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Dict, List, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

import models
import schemas
import firebase_service
from auth import (create_token, get_current_user, user_from_token,
                   hash_password, verify_password, validate_password_strength,
                   MAX_LOGIN_ATTEMPTS, LOCKOUT_MINUTES)
from database import Base, SessionLocal, engine, get_db
from languages import AVAILABLE_LANGUAGES, COMING_SOON, LANGUAGES, is_available, is_valid, unavailable_message
from phone_utils import to_e164
from stt_service import transcribe_audio
from translate_service import translate_text, warm_up
from tts_service import synthesize_speech
from vad import UtteranceSegmenter

load_dotenv()
# force=True: auth.py may already have logged a warning at import time, which would otherwise
# lock the root logger at WARNING and silently hide every INFO line (logins, migrations, calls)
logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s", force=True)
logger = logging.getLogger(__name__)

Base.metadata.create_all(bind=engine)


def run_migrations():
    """Bring an existing database up to the current schema — works for SQLite and PostgreSQL."""
    from sqlalchemy import inspect, text
    inspector = inspect(engine)
    existing = {col["name"] for col in inspector.get_columns("users")}
    additions = []
    for col, ddl in [
        ("phone", "VARCHAR"),
        ("fcm_token", "VARCHAR"),
        ("is_online", "BOOLEAN DEFAULT FALSE"),
        ("token_version", "INTEGER DEFAULT 0"),
        ("failed_login_attempts", "INTEGER DEFAULT 0"),
        ("locked_until", "TIMESTAMP WITH TIME ZONE"),
        ("phone_verified", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("firebase_uid", "VARCHAR"),
        ("auth_provider", "VARCHAR NOT NULL DEFAULT 'legacy'"),
    ]:
        if col not in existing:
            additions.append(f"ALTER TABLE users ADD COLUMN {col} {ddl}")

    if "call_records" in inspector.get_table_names():
        cr_cols = {col["name"] for col in inspector.get_columns("call_records")}
        if "status" not in cr_cols:
            additions.append("ALTER TABLE call_records ADD COLUMN status VARCHAR DEFAULT 'completed'")

    with engine.connect() as conn:
        for sql in additions:
            conn.execute(text(sql))
            logger.info(f"Migration: {sql}")

        # email and password_hash became optional (phone-only / Google-only accounts)
        if engine.dialect.name == "sqlite":
            cols = conn.execute(text("PRAGMA table_info(users)")).fetchall()  # cid,name,type,notnull,…
            notnull = {c[1]: c[3] for c in cols}
            if notnull.get("email") or notnull.get("password_hash"):
                # SQLite cannot drop NOT NULL in place: rebuild the table and copy the rows
                old_cols = [c[1] for c in cols]
                conn.execute(text("ALTER TABLE users RENAME TO users_old"))
                for (idx,) in conn.execute(text(
                        "SELECT name FROM sqlite_master WHERE type='index' "
                        "AND tbl_name='users_old' AND sql IS NOT NULL")).fetchall():
                    conn.execute(text(f'DROP INDEX "{idx}"'))
                models.User.__table__.create(bind=conn)
                common = ", ".join(c.name for c in models.User.__table__.columns if c.name in old_cols)
                conn.execute(text(f"INSERT INTO users ({common}) SELECT {common} FROM users_old"))
                conn.execute(text("DROP TABLE users_old"))
                logger.info("Migration: users.email / users.password_hash now nullable (table rebuilt)")
        else:
            for col in ("email", "password_hash"):
                conn.execute(text(f"ALTER TABLE users ALTER COLUMN {col} DROP NOT NULL"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_firebase_uid ON users (firebase_uid)"))

        # Store every phone number in E.164 so lookups match verified Firebase numbers
        taken = {p for (p,) in conn.execute(text(
            "SELECT phone FROM users WHERE phone LIKE '+%'")).fetchall()}
        for uid, phone in conn.execute(text(
                "SELECT id, phone FROM users WHERE phone IS NOT NULL AND phone NOT LIKE '+%'")).fetchall():
            e164 = to_e164(phone)
            if e164 and e164 not in taken:
                conn.execute(text("UPDATE users SET phone = :p WHERE id = :i"), {"p": e164, "i": uid})
                taken.add(e164)
        for bid, phone in conn.execute(text(
                "SELECT id, blocked_phone FROM blocked_users WHERE blocked_phone NOT LIKE '+%'")).fetchall():
            e164 = to_e164(phone)
            if e164:
                conn.execute(text("UPDATE blocked_users SET blocked_phone = :p WHERE id = :i"),
                             {"p": e164, "i": bid})
        conn.commit()


run_migrations()

# Old email+password endpoints (/auth/register, /auth/login, /auth/change-password) are kept so
# app versions already installed keep working. Set ALLOW_LEGACY_PASSWORD_AUTH=false once every
# user has the Firebase-login version of the app.
ALLOW_LEGACY_PASSWORD_AUTH = os.getenv("ALLOW_LEGACY_PASSWORD_AUTH", "true").lower() != "false"

app = FastAPI(title="LangCall API", version="2.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

executor = ThreadPoolExecutor(max_workers=10)

# room_id → {slot: ws, lang_slot: language}
rooms: Dict[str, dict] = {}
# user_id → notification WebSocket
notify_sockets: Dict[int, WebSocket] = {}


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


async def push_notification(user_id: int, payload: dict):
    ws = notify_sockets.get(user_id)
    if ws:
        try:
            await ws.send_text(json.dumps(payload))
        except Exception:
            notify_sockets.pop(user_id, None)


# ───────────────────────── AUTH ─────────────────────────

@app.post("/auth/register", response_model=schemas.TokenResponse, status_code=201)
def register(payload: schemas.UserRegister, db: Session = Depends(get_db)):
    """Legacy email+password registration (old app versions). New app uses POST /auth/firebase."""
    require_legacy_auth()
    # Server-side validation (cannot be bypassed by skipping the app)
    validate_password_strength(payload.password)
    if not is_available(payload.preferred_language):
        raise HTTPException(400, unavailable_message(payload.preferred_language))

    # Normalise email to lowercase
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
    logger.info(f"New user registered: id={user.id} email={email}")
    return schemas.TokenResponse(
        access_token=create_token(user.id, user.token_version),
        user=schemas.UserResponse.model_validate(user),
    )


@app.post("/auth/login", response_model=schemas.TokenResponse)
def login(payload: schemas.UserLogin, db: Session = Depends(get_db)):
    """Legacy email+password login (old app versions). New app uses POST /auth/firebase."""
    require_legacy_auth()
    email = payload.email.strip().lower()
    user = db.query(models.User).filter(models.User.email == email).first()
    if user and not user.password_hash:
        raise HTTPException(400, "This account signs in with Google, mobile OTP or the new email login. "
                                 "Please update the app.")

    # ── Account lockout check ────────────────────────────────────────────────
    if user and user.locked_until:
        if datetime.now(timezone.utc) < user.locked_until.replace(tzinfo=timezone.utc):
            mins_left = int((user.locked_until.replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)).total_seconds() / 60) + 1
            raise HTTPException(
                429,
                f"Too many failed attempts. Account locked for {mins_left} more minute(s)."
            )
        else:
            # Lockout expired — reset
            user.failed_login_attempts = 0
            user.locked_until = None
            db.commit()

    # ── Credential check ─────────────────────────────────────────────────────
    if not user or not verify_password(payload.password, user.password_hash):
        if user:
            attempts = (user.failed_login_attempts or 0) + 1
            user.failed_login_attempts = attempts
            if attempts >= MAX_LOGIN_ATTEMPTS:
                from datetime import timedelta
                user.locked_until = datetime.now(timezone.utc) + timedelta(minutes=LOCKOUT_MINUTES)
                user.failed_login_attempts = 0
                db.commit()
                raise HTTPException(
                    429,
                    f"Too many failed attempts. Account locked for {LOCKOUT_MINUTES} minutes."
                )
            db.commit()
            remaining = MAX_LOGIN_ATTEMPTS - attempts
            raise HTTPException(401, f"Incorrect password. {remaining} attempt(s) remaining before lockout.")
        raise HTTPException(401, "No account found with that email address.")

    # ── Success ───────────────────────────────────────────────────────────────
    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()
    db.refresh(user)
    logger.info(f"Login: user id={user.id}")
    return schemas.TokenResponse(
        access_token=create_token(user.id, user.token_version or 0),
        user=schemas.UserResponse.model_validate(user),
    )


@app.post("/auth/firebase", response_model=schemas.FirebaseLoginResponse)
def firebase_login(payload: schemas.FirebaseLoginRequest, db: Session = Depends(get_db)):
    """Exchange a Firebase ID token (email, Google or phone-OTP sign-in) for a LangCall session.

    Also used to attach a mobile number: after the app verifies a number with OTP and links it
    to the signed-in Firebase user, it calls this again and the verified number is saved.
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

    if user is None:
        language = payload.preferred_language if (payload.preferred_language and is_available(payload.preferred_language)) else None
        name = (payload.name or ident.name or "").strip()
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


# ───────────────────────── CHANGE PASSWORD ──────────────

@app.put("/auth/change-password")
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
def get_me(current_user: models.User = Depends(get_current_user)):
    return current_user


@app.put("/users/me/profile", response_model=schemas.UserResponse)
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


@app.get("/users/phone/{phone}", response_model=schemas.UserResponse)
def find_by_phone(
    phone: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user = db.query(models.User).filter(models.User.phone == normalize_phone(phone)).first()
    if not user:
        raise HTTPException(404, "No LangCall user found with that phone number")
    return user


# ───────────────────────── BLOCK USER ─────────────────────────

@app.post("/users/block/{phone}")
def block_user(
    phone: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    clean = normalize_phone(phone)
    existing = db.query(models.BlockedUser).filter(
        models.BlockedUser.blocker_id == current_user.id,
        models.BlockedUser.blocked_phone == clean,
    ).first()
    if existing:
        return {"status": "already blocked"}
    db.add(models.BlockedUser(blocker_id=current_user.id, blocked_phone=clean))
    db.commit()
    return {"status": "blocked"}


@app.delete("/users/block/{phone}")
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
    rows = db.query(models.BlockedUser).filter(
        models.BlockedUser.blocker_id == current_user.id
    ).all()
    return {"blocked": [r.blocked_phone for r in rows]}


@app.get("/languages")
def get_languages():
    return {
        "languages": {k: LANGUAGES[k]["label"] for k in AVAILABLE_LANGUAGES},
        "coming_soon": {k: LANGUAGES[k]["label"] for k in LANGUAGES if k in COMING_SOON},
    }


# ───────────────────────── CALL ─────────────────────────

@app.post("/call/initiate", response_model=schemas.CallResponse)
async def initiate_call(
    payload: schemas.InitiateCallRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not is_available(payload.caller_language):
        raise HTTPException(400, unavailable_message(payload.caller_language))
    callee_phone = normalize_phone(payload.callee_phone)
    callee = db.query(models.User).filter(models.User.phone == callee_phone).first()
    if not callee:
        raise HTTPException(404, "No LangCall user found with that phone number")
    if callee.id == current_user.id:
        raise HTTPException(400, "You cannot call yourself")

    # Check if callee has blocked the caller
    caller_phone = current_user.phone or ""
    if caller_phone:
        blocked = db.query(models.BlockedUser).filter(
            models.BlockedUser.blocker_id == callee.id,
            models.BlockedUser.blocked_phone == caller_phone,
        ).first()
        if blocked:
            raise HTTPException(404, "No LangCall user found with that phone number")

    room_id = make_room_id()

    pending = models.PendingCall(
        room_id=room_id,
        caller_id=current_user.id,
        caller_name=current_user.name,
        caller_language=payload.caller_language,
        callee_id=callee.id,
    )
    db.add(pending)
    db.commit()
    db.refresh(pending)

    # Push real-time notification to callee via notify WebSocket
    await push_notification(callee.id, {
        "type": "incoming_call",
        "call_id": pending.id,
        "room_id": room_id,
        "from_name": current_user.name,
        "from_language": payload.caller_language,
        "from_phone": current_user.phone or "",
    })

    return schemas.CallResponse(
        room_id=room_id,
        callee_name=callee.name,
        callee_language=callee.preferred_language,
        message=f"Calling {callee.name}…",
    )


@app.get("/call/pending")
def get_pending_calls(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Polling fallback — check for unanswered incoming calls."""
    calls = (
        db.query(models.PendingCall)
        .filter(models.PendingCall.callee_id == current_user.id,
                models.PendingCall.answered == False)  # noqa: E712
        .order_by(models.PendingCall.created_at.desc())
        .limit(5)
        .all()
    )
    return {"calls": [
        {"call_id": c.id, "room_id": c.room_id,
         "from_name": c.caller_name, "from_language": c.caller_language}
        for c in calls
    ]}


@app.post("/call/record")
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
    record = models.CallRecord(
        room_id=payload.room_id,
        caller_id=payload.caller_id,
        callee_id=payload.callee_id,
        caller_name=payload.caller_name,
        callee_name=payload.callee_name,
        caller_language=payload.caller_language,
        callee_language=payload.callee_language,
        duration_seconds=payload.duration_seconds,
        status=payload.status,
        ended_at=datetime.now(timezone.utc),
    )
    db.add(record)
    db.commit()
    return {"status": "saved"}


@app.get("/call/history")
def get_call_history(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return the last 50 calls the current user was part of."""
    records = (
        db.query(models.CallRecord)
        .filter(
            (models.CallRecord.caller_id == current_user.id) |
            (models.CallRecord.callee_id == current_user.id)
        )
        .order_by(models.CallRecord.started_at.desc())
        .limit(50)
        .all()
    )
    result = []
    for r in records:
        is_caller = r.caller_id == current_user.id
        other_id = r.callee_id if is_caller else r.caller_id
        other_user = db.query(models.User).filter(models.User.id == other_id).first()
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
            "other_phone": other_user.phone if other_user else None,
        })
    return {"history": result}


@app.post("/call/answer/{call_id}")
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
    call.answered = True
    db.commit()
    return {"room_id": call.room_id, "caller_language": call.caller_language}


# ───────────────────────── NOTIFY WEBSOCKET ─────────────────────────

@app.websocket("/notify")
async def notify_ws(
    websocket: WebSocket,
    token: Optional[str] = Query(default=None),
):
    """Persistent connection for incoming call notifications (no room needed)."""
    with SessionLocal() as db:
        user = user_from_token(token, db)
        user_id = user.id if user else None
    if user_id is None:   # bad, expired, or revoked (logged-out) token
        await websocket.close(code=4001)
        return

    await websocket.accept()
    notify_sockets[user_id] = websocket
    logger.info(f"Notify socket connected: user {user_id}")

    try:
        while True:
            # Keep alive — client sends pings, server echoes
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        pass
    finally:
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
    loop = asyncio.get_event_loop()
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
        payload = {"type": "audio", "original": transcript, "translated": "",
                   "audio_b64": "", "error": "translation_unavailable"}
    else:
        audio_out = await loop.run_in_executor(executor, synthesize_speech, translated, target_lang)
        payload = {
            "type": "audio",
            "original": transcript,
            "translated": translated,
            "audio_b64": base64.b64encode(audio_out).decode() if audio_out else "",
        }
    logger.info(
        f"[PIPELINE] {speaker_lang}→{target_lang} {len(audio_bytes) / 32000:.1f}s audio: "
        f"stt {t_stt - t0:.2f}s, translate {t_tr - t_stt:.2f}s, tts {time.monotonic() - t_tr:.2f}s"
    )
    await _send(target_ws, payload)
    await _send(speaker_ws, {"type": "you_said", "original": transcript, "translated": payload["translated"]})


@app.websocket("/ws/{room_id}")
async def ws_call(
    websocket: WebSocket,
    room_id: str,
    token: Optional[str] = Query(default=None),
):
    with SessionLocal() as db:
        user = user_from_token(token, db)
        user_id = user.id if user else None
        default_lang = user.preferred_language if user else "hindi"
        # Only the caller and callee of this call may enter its room
        is_participant = user_id is not None and db.query(models.PendingCall).filter(
            models.PendingCall.room_id == room_id,
            (models.PendingCall.caller_id == user_id) | (models.PendingCall.callee_id == user_id),
        ).first() is not None
    if user_id is None:
        await websocket.close(code=4001)
        return
    if not is_participant:
        await websocket.close(code=4003)
        return

    await websocket.accept()

    try:
        init_raw = await asyncio.wait_for(websocket.receive_text(), timeout=10)
        init = json.loads(init_raw)
        language = init.get("language") if is_valid(init.get("language", "")) else default_lang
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
    logger.info(f"Room {room_id}: {slot} joined ({language})")
    await websocket.send_text(json.dumps({"type": "joined", "slot": slot, "language": language}))

    # Notify the other participant that their peer has arrived
    if slot == "user_b":
        peer_ws: Optional[WebSocket] = room.get("user_a")
        if peer_ws:
            try:
                await peer_ws.send_text(json.dumps({"type": "peer_joined"}))
            except Exception:
                pass
    elif slot == "user_a":
        # First user in room — start a 45-second timeout waiting for peer
        async def _timeout_watcher():
            await asyncio.sleep(45)
            current_room = rooms.get(room_id, {})
            if "user_b" not in current_room and "user_a" in current_room:
                try:
                    await current_room["user_a"].send_text(
                        json.dumps({"type": "call_timeout", "msg": "No answer — call timed out"})
                    )
                except Exception:
                    pass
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
                sentences.put_nowait(utterance)
            if segmenter.in_speech and not was_speaking:
                # Tell the listener a sentence is on its way, so the pause doesn't feel dead
                await _send(other_ws, {"type": "peer_speaking"})
                asyncio.get_event_loop().run_in_executor(executor, warm_up)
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
            if hung_up:
                await _send(r.get(other_slot), {"type": "peer_left"})
            if not any(k in r for k in ("user_a", "user_b")):
                del rooms[room_id]


@app.get("/health")
def health():
    return {"status": "ok", "rooms": len(rooms), "online_users": len(notify_sockets)}
