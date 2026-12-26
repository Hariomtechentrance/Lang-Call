"""Minutes: what a call costs and who pays.

  • Every mobile number gets FREE_MINUTES once (when an account with that number is first seen),
    so deleting the account and signing up again doesn't give another free batch.
  • Minutes are bought as packs on Google Play (play_billing.py checks each purchase with Google).
  • The caller pays, per second, only while both people are connected. Answering is free.

The balance is kept in seconds on users.balance_seconds, and every change to it is written in
the same transaction as a WalletEntry row, so the history always adds up to the balance.
"""
import hashlib
import logging
import time
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import config
import models
from database import SessionLocal

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def phone_key(phone: str) -> str:
    return hashlib.sha256(f"langcall-free-minutes:{phone}".encode()).hexdigest()


def play_account_id(user_id: int) -> str:
    """Sent to Google Play with each purchase and checked when it comes back, so a purchase can
    only add minutes to the account that made it. A one-way hash, as Google asks (no personal data)."""
    return hashlib.sha256(f"langcall-user:{user_id}".encode()).hexdigest()


def _locked_user(db: Session, user_id: int) -> Optional[models.User]:
    # FOR UPDATE on PostgreSQL: two calls (or a call and a purchase) can't overwrite each other's change
    return db.query(models.User).filter(models.User.id == user_id).with_for_update().first()


def give_free_minutes(db: Session, user: models.User) -> bool:
    """Gives this account its free minutes if it has a mobile number that never had them. Idempotent."""
    if not config.BILLING_ENABLED or config.FREE_MINUTES <= 0 or not user.phone or user.free_minutes_at:
        return False
    key = phone_key(user.phone)
    already = db.get(models.FreeMinutesClaim, key) is not None
    try:
        locked = _locked_user(db, user.id)
        if locked is None or locked.free_minutes_at:
            db.commit()                     # releases the row lock; nothing changed
            return False
        locked.free_minutes_at = utcnow()   # checked once per account, even when the number had them
        if not already:
            seconds = config.FREE_MINUTES * 60
            db.add(models.FreeMinutesClaim(phone_hash=key))
            locked.balance_seconds = (locked.balance_seconds or 0) + seconds
            db.add(models.WalletEntry(user_id=user.id, kind="free", seconds=seconds,
                                      label=f"{config.FREE_MINUTES} free minutes"))
        db.commit()
    except IntegrityError:
        # The same number was claimed at the same moment by another request: that one won
        db.rollback()
        return False
    db.refresh(user)
    if not already:
        logger.info(f"Free minutes: user {user.id} got {config.FREE_MINUTES}")
    return not already


def credit(db: Session, user: models.User, kind: str, seconds: int, label: str,
           ref: Optional[str] = None) -> bool:
    """Adds minutes. With a ref, the same ref is only ever credited once (returns False the
    second time, e.g. when the app sends the same Google Play purchase again)."""
    if ref and db.query(models.WalletEntry).filter(models.WalletEntry.kind == kind,
                                                   models.WalletEntry.ref == ref).first():
        return False
    try:
        locked = _locked_user(db, user.id)
        locked.balance_seconds = (locked.balance_seconds or 0) + seconds
        db.add(models.WalletEntry(user_id=user.id, kind=kind, seconds=seconds, ref=ref, label=label))
        db.commit()
    except IntegrityError:
        db.rollback()        # the same purchase, sent twice at once: the other request credited it
        return False
    db.refresh(user)
    return True


def charge_call(user_id: int, room_id: str, seconds: int, label: str) -> int:
    """Takes up to `seconds` off the caller's minutes for this call. Returns what is left.
    Never goes below zero. Runs in a thread (its own database session)."""
    with SessionLocal() as db:
        user = _locked_user(db, user_id)
        if user is None:            # the caller deleted their account mid-call
            return 0
        take = min(max(seconds, 0), max(user.balance_seconds or 0, 0))
        if take:
            user.balance_seconds -= take
            entry = db.query(models.WalletEntry).filter(models.WalletEntry.kind == "call",
                                                        models.WalletEntry.ref == room_id).first()
            if entry is None:
                db.add(models.WalletEntry(user_id=user_id, kind="call", seconds=-take, ref=room_id,
                                          label=label[:120]))
            else:
                entry.seconds -= take
        db.commit()
        return user.balance_seconds


def history(db: Session, user_id: int, limit: int = 30) -> list:
    rows = (db.query(models.WalletEntry).filter(models.WalletEntry.user_id == user_id)
            .order_by(models.WalletEntry.created_at.desc(), models.WalletEntry.id.desc()).limit(limit).all())
    return [{"kind": r.kind, "seconds": r.seconds, "label": r.label,
             "at": r.created_at.isoformat() if r.created_at else ""} for r in rows]


class CallMeter:
    """Counts the seconds both people are connected, for the caller to pay.

    The call's WebSocket handlers tell it whenever someone joins or leaves (update); the billing
    task takes the whole seconds counted so far (take). Only touched from the event loop.
    """

    def __init__(self, payer_id: int, label: str):
        self.payer_id = payer_id
        self.label = label
        self._since: Optional[float] = None    # when both were last connected from, if they are
        self._owed = 0.0

    def update(self, both_connected: bool) -> None:
        now = time.monotonic()
        if self._since is not None:
            self._owed += now - self._since
        self._since = now if both_connected else None

    @property
    def running(self) -> bool:
        return self._since is not None

    def give_back(self, seconds: int) -> None:
        """Seconds that couldn't be charged (database trouble): they are charged with the next ones."""
        self._owed += seconds

    def take(self, everything: bool = False) -> int:
        """Whole seconds counted so far. The fraction waits for the next take, unless everything."""
        self.update(self.running)
        n = round(self._owed) if everything else int(self._owed)
        self._owed = max(0.0, self._owed - n)
        return n
