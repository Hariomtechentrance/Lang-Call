"""The admin panel: a web page at /admin for the people listed in ADMIN_EMAILS.

Sign-in: the page signs in with Firebase (Google, or email + password with a verified address),
sends the Firebase ID token to POST /admin/api/session, and gets an admin session cookie
(HttpOnly, SameSite=Strict, valid ADMIN_SESSION_HOURS). Every /admin/api request must also carry
the header "X-LangCall-Admin: 1", which another website can't make a browser send (CSRF).
Taking an address out of ADMIN_EMAILS ends that admin's access at their next request.

Admins can see users, calls (live and past), minutes, reports and the server's health, and can
suspend / restore / delete accounts, add or take away minutes, end live calls and close reports.
Every change is written to admin_actions (the audit log) with the admin's email and reason.

Admins never see what was said on a call: the server doesn't keep it.
"""
import hashlib
import hmac
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from jose import JWTError, jwt
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

import accounts
import config
import firebase_service
import grievances
import legal
import live
import metrics
import models
import push
import ratelimit
import schemas
import wallet
from auth import SUSPENDED_MESSAGE
from database import engine, get_db

logger = logging.getLogger("langcall")

router = APIRouter(prefix="/admin/api", include_in_schema=False)
PAGE_DIR = Path(__file__).resolve().parent / "admin"
COOKIE = "langcall_admin"
HEADER = "x-langcall-admin"
IST = timezone(timedelta(hours=5, minutes=30))     # India has no daylight saving: a fixed offset is exact
CALL_STATUSES = {"completed", "missed", "timeout", "declined"}
REPORT_STATUSES = ("open", "resolved", "dismissed")
# A key of its own for admin sessions, so an app session token can never pass as one (or the reverse)
_KEY = hmac.new(config.SECRET_KEY.encode(), b"langcall-admin-session", hashlib.sha256).hexdigest()


def install(app: FastAPI) -> None:
    app.include_router(router)
    app.mount("/admin/assets", StaticFiles(directory=PAGE_DIR / "assets"), name="admin-assets")
    app.add_api_route("/admin", admin_page, methods=["GET"], include_in_schema=False)
    app.add_api_route("/admin/", admin_page, methods=["GET"], include_in_schema=False)


# ───────────────────────── PAGE ─────────────────────────

def _emulator() -> Optional[str]:
    host = config.FIREBASE_AUTH_EMULATOR_HOST
    return f"http://{host}" if host and not config.IS_PRODUCTION else None


def _csp() -> str:
    """Only this server's own files run on the page, plus Google's sign-in scripts."""
    connect = ["'self'", "https://identitytoolkit.googleapis.com", "https://securetoken.googleapis.com",
               "https://www.googleapis.com", "https://apis.google.com"]
    frames = ["https://apis.google.com"]
    if config.FIREBASE_AUTH_DOMAIN:
        frames.append(f"https://{config.FIREBASE_AUTH_DOMAIN}")
    emulator = _emulator()
    if emulator:
        connect.append(emulator)
        frames.append(emulator)
    return "; ".join([
        "default-src 'self'",
        "script-src 'self' https://www.gstatic.com https://apis.google.com",
        "connect-src " + " ".join(connect),
        "frame-src " + " ".join(frames),
        "img-src 'self' data:",
        "style-src 'self'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
        "object-src 'none'",
    ])


def admin_page():
    return FileResponse(PAGE_DIR / "index.html", media_type="text/html",
                        headers={"Content-Security-Policy": _csp(), "Cache-Control": "no-store"})


# ───────────────────────── SIGN-IN ─────────────────────────

def _check_header(request: Request) -> None:
    if request.headers.get(HEADER) != "1":
        raise HTTPException(403, "Admin requests must come from the admin panel.")


def _masked(email: str) -> str:
    name, _, domain = email.partition("@")
    return f"{name[:2]}…@{domain}" if domain else "an account without an email"


def require_admin(request: Request) -> str:
    """FastAPI dependency: the signed-in admin's email."""
    if not config.ADMIN_EMAILS:
        raise HTTPException(404, "Not Found")
    _check_header(request)
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Please sign in.")
    try:
        claims = jwt.decode(token, _KEY, algorithms=["HS256"])
    except JWTError:
        raise HTTPException(401, "Your admin session has ended. Please sign in again.")
    email = str(claims.get("email", ""))
    if claims.get("typ") != "admin" or email not in config.ADMIN_EMAILS:
        raise HTTPException(401, "This account is no longer an admin.")
    ratelimit.check(f"admin:{email}", 600, 60)
    return email


@router.get("/config")
def admin_config():
    """What the sign-in page needs. The Firebase web settings are public by design."""
    emulator = _emulator()
    api_key = config.FIREBASE_WEB_API_KEY or ("fake-api-key" if emulator else "")
    enabled = bool(config.ADMIN_EMAILS)
    return {
        "enabled": enabled,
        "ready": enabled and bool(api_key) and bool(config.FIREBASE_PROJECT_ID or emulator),
        "firebase": {"apiKey": api_key, "authDomain": config.FIREBASE_AUTH_DOMAIN,
                     "projectId": config.FIREBASE_PROJECT_ID or "demo-langcall"},
        "emulator": emulator,
    }


@router.post("/session", dependencies=[ratelimit.per_ip("admin_session", 10, 60)])
def create_session(payload: schemas.AdminSessionRequest, request: Request, response: Response,
                   db: Session = Depends(get_db)):
    if not config.ADMIN_EMAILS:
        raise HTTPException(404, "Not Found")
    _check_header(request)
    try:
        ident = firebase_service.verify_id_token(payload.id_token)
    except firebase_service.FirebaseNotConfigured:
        raise HTTPException(503, "Sign-in is not configured on the server (FIREBASE_PROJECT_ID).")
    except firebase_service.InvalidFirebaseToken:
        raise HTTPException(401, "Sign-in expired or invalid. Please try again.")
    email = (ident.email or "").strip().lower()
    if not email or not ident.email_verified or email not in config.ADMIN_EMAILS:
        logger.warning(f"Admin sign-in refused for {_masked(email)}")
        raise HTTPException(403, "This account isn't a LangCall admin. Sign in with an admin account.")
    now = int(time.time())
    token = jwt.encode({"typ": "admin", "email": email, "iat": now,
                        "exp": now + config.ADMIN_SESSION_HOURS * 3600}, _KEY, algorithm="HS256")
    response.set_cookie(COOKIE, token, max_age=config.ADMIN_SESSION_HOURS * 3600, path="/admin",
                        httponly=True, secure=config.IS_PRODUCTION, samesite="strict")
    _audit(db, email, "sign_in", None, None)
    return {"email": email, "hours": config.ADMIN_SESSION_HOURS}


@router.delete("/session")
def end_session(request: Request, response: Response):
    _check_header(request)
    response.delete_cookie(COOKIE, path="/admin", httponly=True, secure=config.IS_PRODUCTION, samesite="strict")
    return {"status": "signed out"}


@router.get("/me")
def me(admin: str = Depends(require_admin)):
    return {"email": admin}


# ───────────────────────── HELPERS ─────────────────────────

def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _iso(dt: Optional[datetime]) -> Optional[str]:
    d = _aware(dt)
    return d.isoformat() if d else None


def _ist_midnight(days_ago: int = 0) -> datetime:
    """The start of a day in India, as a UTC time (what the database compares against)."""
    now = datetime.now(IST)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_ago)
    return start.astimezone(timezone.utc)


def _audit(db: Session, admin: str, action: str, target: Optional[int], details: Optional[str]) -> None:
    db.add(models.AdminAction(admin_email=admin, action=action, target_user_id=target,
                              details=details[:500] if details else None))
    db.commit()
    logger.info(f"Admin {_masked(admin)}: {action}" + (f" user {target}" if target else ""))


def _get_user(db: Session, user_id: int) -> models.User:
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if user is None:
        raise HTTPException(404, "No account with that id (it may have been deleted).")
    return user


def _people(db: Session, ids: Iterable[int]) -> Dict[int, models.User]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {u.id: u for u in db.query(models.User).filter(models.User.id.in_(ids)).all()}


def _person(users: Dict[int, models.User], user_id: int, fallback_name: str = "") -> Optional[dict]:
    if not user_id:
        return None if not fallback_name else {"id": 0, "name": fallback_name, "deleted": True}
    u = users.get(user_id)
    if u is None:
        return {"id": user_id, "name": fallback_name or f"Deleted account #{user_id}", "deleted": True}
    return {"id": u.id, "name": u.name, "phone": u.phone, "suspended": u.disabled_at is not None}


def _in_call_ids() -> set:
    return {room.get(f"uid_{s}") for room in list(live.rooms.values()) if live.both_connected(room)
            for s in live.SLOTS}


def _user_row(u: models.User, open_reports: int = 0, in_call: Optional[set] = None) -> dict:
    in_call = _in_call_ids() if in_call is None else in_call
    return {
        "id": u.id,
        "name": u.name,
        "email": u.email,
        "phone": u.phone,
        "phone_verified": bool(u.phone_verified),
        "provider": u.auth_provider,
        "language": u.preferred_language,
        "created_at": _iso(u.created_at),
        "last_seen_at": _iso(u.last_seen_at),
        "online": u.id in live.notify_sockets,
        "in_call": u.id in in_call,
        "balance_seconds": max(u.balance_seconds or 0, 0),
        "suspended": u.disabled_at is not None,
        "suspended_at": _iso(u.disabled_at),
        "suspended_reason": u.disabled_reason,
        "open_reports": open_reports,
        "app_info": u.app_info,
    }


def _open_report_counts(db: Session, ids) -> Dict[int, int]:
    ids = list(ids)
    if not ids:
        return {}
    return dict(db.query(models.Report.reported_id, func.count(models.Report.id))
                .filter(models.Report.reported_id.in_(ids), models.Report.status == "open")
                .group_by(models.Report.reported_id).all())


def _like(term: str) -> str:
    """A LIKE pattern that matches the text as typed (% and _ in it are not wildcards)."""
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _page(query, page: int, per_page: int):
    return query.offset((page - 1) * per_page).limit(per_page).all()


def _sum(query) -> int:
    return int(query.scalar() or 0)


# ───────────────────────── OVERVIEW ─────────────────────────

def _health() -> dict:
    return {
        "database": engine.dialect.name,
        "redis": ratelimit.limiter.ping(),
        "env": config.APP_ENV,
        "billing": config.BILLING_ENABLED,
        "purchases": bool(config.GOOGLE_PLAY_SERVICE_ACCOUNT),
        "uptime_seconds": int(time.time() - metrics.STARTED_AT),
    }


@router.get("/overview")
def overview(admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    U, C, W, R = models.User, models.CallRecord, models.WalletEntry, models.Report
    today, week = _ist_midnight(0), _ist_midnight(6)
    start = _ist_midnight(13)

    days = [(_ist_midnight(13 - i)).astimezone(IST).date() for i in range(14)]
    series = {d: {"date": d.isoformat(), "signups": 0, "calls": 0, "talk_minutes": 0.0} for d in days}
    for (created,) in db.query(U.created_at).filter(U.created_at >= start).all():
        d = _aware(created).astimezone(IST).date()
        if d in series:
            series[d]["signups"] += 1
    for started, duration in db.query(C.started_at, C.duration_seconds).filter(C.started_at >= start).all():
        d = _aware(started).astimezone(IST).date()
        if d in series:
            series[d]["calls"] += 1
            series[d]["talk_minutes"] += (duration or 0) / 60

    calls_today = db.query(C).filter(C.started_at >= today)
    rooms = list(live.rooms.values())
    return {
        "users": {
            "total": _sum(db.query(func.count(U.id))),
            "new_today": _sum(db.query(func.count(U.id)).filter(U.created_at >= today)),
            "new_7d": _sum(db.query(func.count(U.id)).filter(U.created_at >= week)),
            "active_7d": _sum(db.query(func.count(U.id)).filter(U.last_seen_at >= week)),
            "suspended": _sum(db.query(func.count(U.id)).filter(U.disabled_at.isnot(None))),
            "with_number": _sum(db.query(func.count(U.id)).filter(U.phone_verified == True)),  # noqa: E712
        },
        "live": {
            "online": len(live.notify_sockets),
            "calls": sum(1 for r in rooms if live.both_connected(r)),
            "ringing": sum(1 for r in rooms if not live.both_connected(r) and "limit_task" not in r),
        },
        "today": {
            "calls": calls_today.count(),
            "completed": calls_today.filter(C.status == "completed").count(),
            "not_answered": db.query(C).filter(C.started_at >= today,
                                               C.status.in_(["missed", "timeout", "declined"])).count(),
            "talk_minutes": round(_sum(db.query(func.sum(C.duration_seconds)).filter(C.started_at >= today)) / 60, 1),
        },
        "minutes": {
            "bought": round(_sum(db.query(func.sum(W.seconds)).filter(W.kind == "purchase")) / 60),
            "purchases": _sum(db.query(func.count(W.id)).filter(W.kind == "purchase")),
            "bought_today": round(_sum(db.query(func.sum(W.seconds)).filter(
                W.kind == "purchase", W.created_at >= today)) / 60),
            "free_given": round(_sum(db.query(func.sum(W.seconds)).filter(W.kind == "free")) / 60),
            "used": round(-_sum(db.query(func.sum(W.seconds)).filter(W.kind == "call")) / 60),
            "left": round(_sum(db.query(func.sum(U.balance_seconds))) / 60),
        },
        "reports_open": _sum(db.query(func.count(R.id)).filter(R.status == "open")),
        "grievances_open": db.query(models.Grievance).filter(
            models.Grievance.status.in_(("open", "in_progress"))).count(),
        "grievances_overdue": db.query(models.Grievance).filter(
            models.Grievance.status.in_(("open", "in_progress")),
            models.Grievance.due_at < datetime.now(timezone.utc)).count(),
        "series": [dict(v, talk_minutes=round(v["talk_minutes"], 1)) for v in series.values()],
        "pipeline": metrics.snapshot(),
        "health": _health(),
    }


# ───────────────────────── USERS ─────────────────────────

@router.get("/users")
def list_users(
    q: str = Query("", max_length=100),
    status: str = Query("all", pattern="^(all|active|online|suspended|reported)$"),
    page: int = Query(1, ge=1, le=100000),
    per_page: int = Query(50, ge=1, le=200),
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    U = models.User
    query = db.query(U)
    q = q.strip()
    if q:
        like = _like(q)
        conditions = [U.name.ilike(like, escape="\\"), U.email.ilike(like, escape="\\"),
                      U.phone.ilike(like, escape="\\")]
        if q.lstrip("#").isdigit() and len(q.lstrip("#")) < 10:
            conditions.append(U.id == int(q.lstrip("#")))
        digits = "".join(c for c in q if c.isdigit())
        if len(digits) >= 4 and digits != q:      # "98765 43210", "+91-98765…"
            conditions.append(U.phone.like(f"%{digits[-10:]}%"))
        query = query.filter(or_(*conditions))
    if status == "active":
        query = query.filter(U.disabled_at.is_(None))
    elif status == "suspended":
        query = query.filter(U.disabled_at.isnot(None))
    elif status == "online":
        query = query.filter(U.id.in_(list(live.notify_sockets.keys()) or [-1]))
    elif status == "reported":
        reported = db.query(models.Report.reported_id).filter(models.Report.status == "open")
        query = query.filter(U.id.in_(reported))
    total = query.count()
    users = _page(query.order_by(U.id.desc()), page, per_page)
    counts = _open_report_counts(db, (u.id for u in users))
    in_call = _in_call_ids()
    return {"total": total, "page": page, "per_page": per_page,
            "users": [_user_row(u, counts.get(u.id, 0), in_call) for u in users]}


def _report_row(r: models.Report, users: Dict[int, models.User], calls: Dict[str, models.CallRecord],
                counts: Dict[int, int]) -> dict:
    call = calls.get(r.room_id) if r.room_id else None
    reported = _person(users, r.reported_id)
    if reported is not None:
        reported["open_reports"] = counts.get(r.reported_id, 0)
    return {
        "id": r.id, "reason": r.reason, "details": r.details, "status": r.status, "action": r.action,
        "admin_note": r.admin_note, "handled_by": r.handled_by, "handled_at": _iso(r.handled_at),
        "created_at": _iso(r.created_at),
        "reporter": _person(users, r.reporter_id, "Deleted account" if not r.reporter_id else ""),
        "reported": reported,
        "call": None if call is None else {"started_at": _iso(call.started_at), "status": call.status,
                                           "duration_seconds": call.duration_seconds},
    }


def _reports_view(db: Session, rows) -> list:
    users = _people(db, [r.reporter_id for r in rows] + [r.reported_id for r in rows])
    rooms = {r.room_id for r in rows if r.room_id}
    calls = {c.room_id: c for c in db.query(models.CallRecord).filter(models.CallRecord.room_id.in_(rooms)).all()} \
        if rooms else {}
    counts = _open_report_counts(db, {r.reported_id for r in rows})
    return [_report_row(r, users, calls, counts) for r in rows]


@router.get("/users/{user_id}")
def user_detail(user_id: int, admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    u = _get_user(db, user_id)
    C, R, B = models.CallRecord, models.Report, models.BlockedUser
    mine = or_(C.caller_id == u.id, C.callee_id == u.id)
    records = db.query(C).filter(mine).order_by(C.started_at.desc()).limit(50).all()
    calls = []
    for r in records:
        outgoing = r.caller_id == u.id
        calls.append({
            "id": r.id, "room_id": r.room_id, "direction": "outgoing" if outgoing else "incoming",
            "other": {"id": r.callee_id if outgoing else r.caller_id,
                      "name": r.callee_name if outgoing else r.caller_name},
            "my_language": r.caller_language if outgoing else r.callee_language,
            "other_language": r.callee_language if outgoing else r.caller_language,
            "duration_seconds": r.duration_seconds, "status": r.status or "completed",
            "started_at": _iso(r.started_at),
        })
    against = db.query(R).filter(R.reported_id == u.id).order_by(R.created_at.desc()).limit(50).all()
    filed = db.query(R).filter(R.reporter_id == u.id).order_by(R.created_at.desc()).limit(50).all()
    actions = (db.query(models.AdminAction).filter(models.AdminAction.target_user_id == u.id)
               .order_by(models.AdminAction.created_at.desc(), models.AdminAction.id.desc()).limit(50).all())
    open_count = _open_report_counts(db, [u.id]).get(u.id, 0)
    return {
        "user": _user_row(u, open_count),
        "firebase_uid": u.firebase_uid,
        "consent": {"version": u.consent_version, "at": _iso(u.consent_at),
                    "current": u.consent_version == legal.CONSENT_VERSION},
        "push_registered": bool(u.fcm_token),
        "grievances": [_grievance_row(g) for g in db.query(models.Grievance).filter(
            models.Grievance.user_id == u.id).order_by(models.Grievance.created_at.desc()).limit(20)],
        "free_minutes_at": _iso(u.free_minutes_at),
        "stats": {
            "calls": db.query(C).filter(mine).count(),
            "calls_made": db.query(C).filter(C.caller_id == u.id).count(),
            "not_answered": db.query(C).filter(C.callee_id == u.id,
                                               C.status.in_(["missed", "timeout", "declined"])).count(),
            "talk_seconds": _sum(db.query(func.sum(C.duration_seconds)).filter(mine)),
            "blocked_by": db.query(B).filter(B.blocked_phone == u.phone).count() if u.phone else 0,
            "blocks": db.query(B).filter(B.blocker_id == u.id).count(),
            "reports_against": db.query(R).filter(R.reported_id == u.id).count(),
            "reporters": _sum(db.query(func.count(func.distinct(R.reporter_id))).filter(R.reported_id == u.id)),
            "reports_filed": db.query(R).filter(R.reporter_id == u.id).count(),
        },
        "calls": calls,
        "wallet": [{"kind": w.kind, "seconds": w.seconds, "label": w.label, "at": _iso(w.created_at)}
                   for w in db.query(models.WalletEntry).filter(models.WalletEntry.user_id == u.id)
                   .order_by(models.WalletEntry.created_at.desc(), models.WalletEntry.id.desc()).limit(50)],
        "reports_against": _reports_view(db, against),
        "reports_filed": _reports_view(db, filed),
        "admin_actions": [{"at": _iso(a.created_at), "admin": a.admin_email, "action": a.action,
                           "details": a.details} for a in actions],
    }


@router.post("/users/{user_id}/suspend")
async def suspend_user(user_id: int, payload: schemas.AdminReason,
                       admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    def _do() -> bool:
        u = _get_user(db, user_id)
        if u.disabled_at is not None:
            return False
        accounts.suspend(db, u, payload.reason)
        _audit(db, admin, "suspend", u.id, payload.reason)
        return True
    if await run_in_threadpool(_do):
        live.in_background(live.disconnect_user(user_id, SUSPENDED_MESSAGE))
    return {"status": "suspended"}


@router.post("/users/{user_id}/unsuspend")
def unsuspend_user(user_id: int, payload: schemas.AdminReason,
                   admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    u = _get_user(db, user_id)
    if u.disabled_at is None:
        return {"status": "active"}
    accounts.unsuspend(db, u)
    _audit(db, admin, "unsuspend", u.id, payload.reason)
    return {"status": "active"}


def _minutes_text(seconds: int) -> str:
    minutes = abs(seconds) / 60
    return f"{minutes:g} minute{'' if minutes == 1 else 's'}" if minutes >= 1 else f"{abs(seconds)} seconds"


@router.post("/users/{user_id}/minutes")
def adjust_minutes(user_id: int, payload: schemas.AdminMinutes,
                   admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    """Gives (or takes away) minutes. The person sees "N minutes from LangCall" in their app."""
    u = _get_user(db, user_id)
    seconds = payload.minutes * 60
    if seconds < 0:
        seconds = max(seconds, -max(u.balance_seconds or 0, 0))   # never below zero
    if seconds == 0:
        raise HTTPException(400, "Nothing to change: enter minutes to add (or take away from what they have).")
    label = (f"{_minutes_text(seconds)} from LangCall" if seconds > 0
             else f"{_minutes_text(seconds)} removed by LangCall")
    wallet.credit(db, u, "adjustment", seconds, label)
    _audit(db, admin, "minutes", u.id, f"{'+' if seconds > 0 else '−'}{_minutes_text(seconds)}: {payload.reason}")
    return {"balance_seconds": u.balance_seconds}


@router.post("/users/{user_id}/delete")
async def delete_user(user_id: int, payload: schemas.AdminReason,
                      admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    """Deletes the account and its data. They could sign up again: to keep someone out, suspend."""
    def _do():
        u = _get_user(db, user_id)
        name = u.name
        now = datetime.now(timezone.utc)
        db.query(models.Report).filter(models.Report.reported_id == u.id, models.Report.status == "open").update(
            {"status": "resolved", "action": "deleted", "handled_by": admin, "handled_at": now},
            synchronize_session=False)
        accounts.delete_data(db, u, deleted_by=f"admin:{admin}")
        _audit(db, admin, "delete", user_id, f"{name}: {payload.reason}")
    await run_in_threadpool(_do)
    live.in_background(live.disconnect_user(user_id, "This account has been deleted."))
    return {"status": "deleted"}


# ───────────────────────── CALLS ─────────────────────────

@router.get("/calls/live")
def live_calls(admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    snapshot = list(live.rooms.items())
    room_ids = [rid for rid, _ in snapshot]
    pending = {p.room_id: p for p in db.query(models.PendingCall).filter(models.PendingCall.room_id.in_(room_ids)).all()} \
        if room_ids else {}
    ids = [p.caller_id for p in pending.values()] + [p.callee_id for p in pending.values()]
    ids += [room.get(f"uid_{s}") for _, room in snapshot for s in live.SLOTS]
    users = _people(db, ids)
    now = time.time()
    out = []
    for room_id, room in snapshot:
        p = pending.get(room_id)
        caller_id = p.caller_id if p else room.get("uid_user_a")
        callee_id = p.callee_id if p else room.get("uid_user_b")
        connected = [room.get(f"uid_{s}") for s in live.SLOTS if room.get(s) is not None]
        state = ("in_call" if live.both_connected(room)
                 else "ringing" if "limit_task" not in room else "reconnecting")
        langs = {room.get(f"uid_{s}"): room.get(f"lang_{s}") for s in live.SLOTS if room.get(f"uid_{s}")}
        meter = room.get("meter")
        out.append({
            "room_id": room_id,
            "state": state,
            "caller": dict(_person(users, caller_id) or {}, language=langs.get(caller_id) or (p.caller_language if p else None),
                           connected=caller_id in connected),
            "callee": dict(_person(users, callee_id) or {}, language=langs.get(callee_id),
                           connected=callee_id in connected),
            "started_at": _iso(datetime.fromtimestamp(room.get("created", now), timezone.utc)),
            "talk_seconds": int(now - room["connected_at"]) if room.get("connected_at") else 0,
            "billed": meter is not None,
        })
    out.sort(key=lambda c: c["started_at"] or "", reverse=True)
    return {"calls": out, "online": len(live.notify_sockets)}


@router.post("/calls/live/{room_id}/end")
async def end_live_call(room_id: str, payload: schemas.AdminReason,
                        admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    room = live.rooms.get(room_id)
    if room is None:
        raise HTTPException(404, "That call has already ended.")
    caller = room.get("uid_user_a")
    await run_in_threadpool(_audit, db, admin, "end_call", caller, f"Room {room_id[-6:]}: {payload.reason}")
    live.in_background(live.end_call(room_id, "ended_by_admin", {"*": "This call was ended by LangCall."}))
    return {"status": "ended"}


@router.get("/calls")
def call_history(
    user_id: Optional[int] = Query(None, ge=0),
    status: str = Query("all", pattern="^(all|completed|missed|timeout|declined|not_answered)$"),
    page: int = Query(1, ge=1, le=100000),
    per_page: int = Query(50, ge=1, le=200),
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    C = models.CallRecord
    query = db.query(C)
    if user_id is not None:
        query = query.filter(or_(C.caller_id == user_id, C.callee_id == user_id))
    if status == "not_answered":
        query = query.filter(C.status.in_(["missed", "timeout", "declined"]))
    elif status != "all":
        query = query.filter(C.status == status)
    total = query.count()
    rows = _page(query.order_by(C.started_at.desc(), C.id.desc()), page, per_page)
    return {"total": total, "page": page, "per_page": per_page, "calls": [{
        "id": r.id, "room_id": r.room_id,
        "caller": {"id": r.caller_id, "name": r.caller_name, "language": r.caller_language},
        "callee": {"id": r.callee_id, "name": r.callee_name, "language": r.callee_language},
        "duration_seconds": r.duration_seconds, "status": r.status or "completed",
        "started_at": _iso(r.started_at),
    } for r in rows]}


# ───────────────────────── REPORTS ─────────────────────────

@router.get("/reports")
def list_reports(
    status: str = Query("open", pattern="^(open|resolved|dismissed|all)$"),
    page: int = Query(1, ge=1, le=100000),
    per_page: int = Query(30, ge=1, le=100),
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    R = models.Report
    query = db.query(R)
    if status != "all":
        query = query.filter(R.status == status)
    total = query.count()
    rows = _page(query.order_by(R.created_at.desc(), R.id.desc()), page, per_page)
    counts = dict(db.query(R.status, func.count(R.id)).group_by(R.status).all())
    return {"total": total, "page": page, "per_page": per_page,
            "counts": {s: counts.get(s, 0) for s in REPORT_STATUSES},
            "reports": _reports_view(db, rows)}


@router.post("/reports/{report_id}")
async def decide_report(report_id: int, payload: schemas.AdminReportDecision,
                        admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    """Close a report: resolved (with or without suspending the person) or dismissed.
    Suspending also closes every other open report about the same person."""
    if payload.suspend and payload.status != "resolved":
        raise HTTPException(400, "A report that leads to a suspension is resolved, not dismissed.")
    note = (payload.note or "").strip() or None

    def _do():
        r = db.query(models.Report).filter(models.Report.id == report_id).first()
        if r is None:
            raise HTTPException(404, "Report not found.")
        if r.status != "open":
            raise HTTPException(409, f"This report was already {r.status} by {r.handled_by or 'an admin'}.")
        suspended_id = None
        closing = [r]
        if payload.suspend:
            target = db.query(models.User).filter(models.User.id == r.reported_id).first()
            if target is None:
                raise HTTPException(404, "That account no longer exists.")
            if target.disabled_at is None:
                accounts.suspend(db, target, f"Report #{r.id} ({r.reason})" + (f": {note}" if note else ""))
                suspended_id = target.id
            closing = db.query(models.Report).filter(models.Report.reported_id == r.reported_id,
                                                     models.Report.status == "open").all()
        now = datetime.now(timezone.utc)
        for rep in closing:
            rep.status = payload.status
            rep.action = "suspended" if payload.suspend else "none"
            rep.admin_note = note
            rep.handled_by = admin
            rep.handled_at = now
        db.commit()
        _audit(db, admin, f"report_{payload.status}", r.reported_id,
               f"Report #{r.id}" + (f" (+{len(closing) - 1} more)" if len(closing) > 1 else "")
               + (", account suspended" if suspended_id else "") + (f": {note}" if note else ""))
        return suspended_id, len(closing)

    suspended_id, closed = await run_in_threadpool(_do)
    if suspended_id:
        live.in_background(live.disconnect_user(suspended_id, SUSPENDED_MESSAGE))
    return {"status": payload.status, "closed": closed, "suspended": bool(suspended_id)}


# ───────────────────────── AUDIT LOG, SERVER ─────────────────────────

@router.get("/audit")
def audit_log(
    page: int = Query(1, ge=1, le=100000),
    per_page: int = Query(50, ge=1, le=200),
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    A = models.AdminAction
    query = db.query(A)
    total = query.count()
    rows = _page(query.order_by(A.created_at.desc(), A.id.desc()), page, per_page)
    users = _people(db, (a.target_user_id for a in rows))
    return {"total": total, "page": page, "per_page": per_page, "actions": [{
        "id": a.id, "at": _iso(a.created_at), "admin": a.admin_email, "action": a.action,
        "target": _person(users, a.target_user_id) if a.target_user_id else None,
        "details": a.details,
    } for a in rows]}


# ───────────────────────── GRIEVANCES ─────────────────────────

def _grievance_row(g: models.Grievance) -> dict:
    now = datetime.now(timezone.utc)
    due = g.due_at if g.due_at.tzinfo else g.due_at.replace(tzinfo=timezone.utc)
    open_ = g.status in ("open", "in_progress")
    return {
        "id": g.id, "ticket": g.ticket, "user_id": g.user_id, "name": g.name, "email": g.email, "phone": g.phone,
        "category": g.category, "category_label": legal.GRIEVANCE_CATEGORIES.get(g.category, ("Other",))[0],
        "description": g.description, "status": g.status, "response": g.response, "source": g.source,
        "handled_by": g.handled_by, "created_at": _iso(g.created_at), "due_at": _iso(g.due_at),
        "resolved_at": _iso(g.resolved_at), "overdue": open_ and due < now,
        "seconds_left": int((due - now).total_seconds()) if open_ else None,
    }


@router.get("/grievances")
def list_grievances(
    status: str = Query("active", pattern="^(active|open|in_progress|resolved|rejected|overdue|all)$"),
    q: str = Query("", max_length=100),
    page: int = Query(1, ge=1, le=100000),
    per_page: int = Query(30, ge=1, le=100),
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    G = models.Grievance
    query = db.query(G)
    now = datetime.now(timezone.utc)
    if status == "active":
        query = query.filter(G.status.in_(("open", "in_progress")))
    elif status == "overdue":
        query = query.filter(G.status.in_(("open", "in_progress")), G.due_at < now)
    elif status != "all":
        query = query.filter(G.status == status)
    term = q.strip()
    if term:
        like = _like(term)
        query = query.filter(or_(G.ticket.ilike(like, escape="\\"), G.name.ilike(like, escape="\\"),
                                 G.email.ilike(like, escape="\\"), G.phone.ilike(like, escape="\\")))
    total = query.count()
    active = status in ("active", "overdue", "open", "in_progress")
    order = (G.due_at.asc(), G.id.asc()) if active else (G.created_at.desc(), G.id.desc())
    rows = _page(query.order_by(*order), page, per_page)
    counts = dict(db.query(G.status, func.count(G.id)).group_by(G.status).all())
    overdue = db.query(G).filter(G.status.in_(("open", "in_progress")), G.due_at < now).count()
    return {"total": total, "page": page, "per_page": per_page,
            "counts": dict({s: counts.get(s, 0) for s in grievances.STATUSES}, overdue=overdue),
            "grievances": [_grievance_row(g) for g in rows]}


@router.post("/grievances/{grievance_id}")
def update_grievance(grievance_id: int, payload: schemas.AdminGrievanceUpdate,
                     admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    g = db.get(models.Grievance, grievance_id)
    if not g:
        raise HTTPException(404, "No such complaint")
    response = (payload.response or "").strip()
    if payload.status in ("resolved", "rejected") and not response:
        raise HTTPException(400, "Write the answer the person will see before closing the complaint.")
    g.status = payload.status
    if response:
        g.response = response
    g.handled_by = admin
    g.resolved_at = datetime.now(timezone.utc) if payload.status in ("resolved", "rejected") else None
    _audit(db, admin, f"grievance_{payload.status}", g.user_id, f"{g.ticket}" + (f": {response[:300]}" if response else ""))
    return _grievance_row(g)


# ───────────────────────── LAWFUL REQUESTS & RECORDS ─────────────────────────

@router.post("/users/{user_id}/export")
def export_user(user_id: int, payload: schemas.AdminReason,
                admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    """Everything held about one account, e.g. for a police request under the IT Act or the person's
    own request. Logged in the audit log with the reason."""
    import main   # the same export the person gets in the app
    u = _get_user(db, user_id)
    data = main.export_user_data(db, u)
    _audit(db, admin, "export", user_id, payload.reason)
    return data


@router.get("/deleted")
def deleted_accounts(q: str = Query("", max_length=100), admin: str = Depends(require_admin),
                     db: Session = Depends(get_db)):
    """Registration details of accounts deleted in the last 180 days (IT Rules 2021 rule 3(1)(h))."""
    D = models.DeletedAccount
    query = db.query(D)
    term = q.strip()
    if term:
        like = _like(term)
        query = query.filter(or_(D.name.ilike(like, escape="\\"), D.email.ilike(like, escape="\\"),
                                 D.phone.ilike(like, escape="\\")))
    rows = query.order_by(D.deleted_at.desc()).limit(100).all()
    return {"total": query.count(), "accounts": [{
        "user_id": d.user_id, "name": d.name, "email": d.email, "phone": d.phone,
        "registered_at": _iso(d.registered_at), "deleted_at": _iso(d.deleted_at),
        "deleted_by": d.deleted_by, "purge_after": _iso(d.purge_after)} for d in rows]}


def _checklist() -> list:
    """What still stands between this server and a public launch (shown on the Server page)."""
    missing = config.missing_business_details()
    items = [
        ("Business details on the public pages", not missing,
         "Set " + ", ".join(missing) if missing else "Company, address, Grievance Officer and website are shown"),
        ("Production settings", config.IS_PRODUCTION, "Running in production mode" if config.IS_PRODUCTION
         else "APP_ENV is not production (fine for testing)"),
        ("Incoming calls by push message", push.enabled(), "FIREBASE_SERVICE_ACCOUNT is set" if push.enabled()
         else "Set FIREBASE_SERVICE_ACCOUNT. Without it, phones may miss calls when the app is closed"),
        ("Selling minutes on Google Play", bool(config.GOOGLE_PLAY_SERVICE_ACCOUNT),
         "Google Play key is set" if config.GOOGLE_PLAY_SERVICE_ACCOUNT else "Set GOOGLE_PLAY_SERVICE_ACCOUNT"),
        ("Shared rate limits (Redis)", ratelimit.limiter.backend != "memory",
         f"Rate limits: {ratelimit.limiter.backend}"),
        ("Error reports", bool(config.SENTRY_DSN), "Sentry is on" if config.SENTRY_DSN else "Optional: set SENTRY_DSN"),
        ("Data and logs in India", "india" in config.DATA_LOCATION.lower() or "bengaluru" in config.DATA_LOCATION.lower()
         or "mumbai" in config.DATA_LOCATION.lower() or "bangalore" in config.DATA_LOCATION.lower(),
         f"Servers: {config.DATA_LOCATION}. CERT-In asks for a copy of logs kept in India for 180 days"),
        ("Consent screen", config.REQUIRE_CONSENT, f"Terms + Privacy version {legal.CONSENT_VERSION}"),
    ]
    return [{"item": a, "ok": bool(b), "detail": c} for a, b, c in items]


@router.get("/server")
def server_status(admin: str = Depends(require_admin)):
    return {
        "health": _health(),
        "pipeline": metrics.snapshot(),
        "logs": metrics.recent_logs.latest(100),
        "checklist": _checklist(),
        "settings": {
            "free_minutes": config.FREE_MINUTES,
            "max_call_minutes": config.MAX_CALL_MINUTES,
            "minute_packs": config.MINUTE_PACKS,
            "rate_limits": ratelimit.limiter.backend,
            "error_reports": bool(config.SENTRY_DSN),
            "legacy_password_login": config.ALLOW_LEGACY_PASSWORD_AUTH,
            "logs_call_text": config.LOG_TRANSCRIPTS,
            "admins": sorted(config.ADMIN_EMAILS),
        },
    }
