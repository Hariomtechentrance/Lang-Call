"""Changes to whole accounts, shared by the app's own endpoints and the admin panel."""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

import legal
import models

logger = logging.getLogger("langcall")

DELETED_NAME = "Deleted user"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def suspend(db: Session, user: models.User, reason: str) -> None:
    """Every request, call and sign-in from this account is refused from now on (auth.py checks
    disabled_at), and its sessions end. The caller then drops its live connections (live.py)."""
    user.disabled_at = utcnow()
    user.disabled_reason = reason[:300]
    user.token_version = (user.token_version or 0) + 1
    # Calls to this account that are still ringing stop
    db.query(models.PendingCall).filter(
        (models.PendingCall.caller_id == user.id) | (models.PendingCall.callee_id == user.id),
        models.PendingCall.answered == False,  # noqa: E712
        models.PendingCall.ended_at.is_(None),
    ).update({"ended_at": utcnow()}, synchronize_session=False)
    db.commit()
    logger.info(f"Account suspended: user id={user.id}")


def unsuspend(db: Session, user: models.User) -> None:
    user.disabled_at = None
    user.disabled_reason = None
    db.commit()
    logger.info(f"Account restored: user id={user.id}")


def delete_data(db: Session, user: models.User, deleted_by: str = "user") -> None:
    """Deletes the account and everything about it (Google Play and India's DPDP Act).

    The other person's call history keeps the call itself (it is their record too), with this
    account's name replaced by "Deleted user". Reports this person filed stay (they are about
    someone else) but no longer say who filed them. The Firebase sign-in is deleted by the app.

    Only the registration details (name, email, number, sign-up date) are kept, for 180 days, in
    deleted_accounts: the IT Rules 2021 (rule 3(1)(h)) require it. purge_expired removes them.
    """
    uid = user.id
    db.add(models.DeletedAccount(
        user_id=uid, name=user.name, email=user.email, phone=user.phone, firebase_uid=user.firebase_uid,
        registered_at=user.created_at, deleted_by=deleted_by[:260],
        purge_after=utcnow() + timedelta(days=legal.DELETED_ACCOUNT_KEEP_DAYS)))
    db.query(models.ConsentRecord).filter(models.ConsentRecord.user_id == uid).delete(synchronize_session=False)
    # Complaints stay with the Grievance Officer (they hold their own contact details)
    db.query(models.Grievance).filter(models.Grievance.user_id == uid).update(
        {"user_id": None}, synchronize_session=False)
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
    db.query(models.Report).filter(models.Report.reporter_id == uid).update(
        {"reporter_id": 0}, synchronize_session=False)
    db.delete(user)
    db.commit()
    logger.info(f"Account deleted: user id={uid}")


CLOSED_CASE_KEEP_DAYS = 3 * 365   # the Privacy Policy: closed reports and complaints, up to 3 years


def purge_expired(db: Session) -> int:
    """What the Privacy Policy promises to delete: deleted-account records after 180 days, and
    closed reports and complaints after 3 years. Runs hourly (main._housekeeping)."""
    now = utcnow()
    n = db.query(models.DeletedAccount).filter(models.DeletedAccount.purge_after < now).delete(
        synchronize_session=False)
    old = now - timedelta(days=CLOSED_CASE_KEEP_DAYS)
    n_reports = db.query(models.Report).filter(models.Report.status != "open",
                                               models.Report.created_at < old).delete(synchronize_session=False)
    n_griev = db.query(models.Grievance).filter(models.Grievance.status.in_(("resolved", "rejected")),
                                                models.Grievance.created_at < old).delete(synchronize_session=False)
    db.commit()
    if n or n_reports or n_griev:
        logger.info(f"Removed {n} deleted-account record(s) past 180 days, {n_reports} report(s) and "
                    f"{n_griev} complaint(s) closed over 3 years ago")
    return n + n_reports + n_griev
