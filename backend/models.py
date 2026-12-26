from sqlalchemy import Boolean, Column, DateTime, Index, Integer, String
from sqlalchemy.sql import func
from database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    # email is optional: users who sign in with only a mobile number have none
    email = Column(String, unique=True, index=True, nullable=True)
    # phone is stored in E.164 (+919876543210) and is only ever set from a number
    # verified by SMS OTP (Firebase), so nobody can claim someone else's number
    phone = Column(String, unique=True, index=True, nullable=True)
    phone_verified = Column(Boolean, default=False, nullable=False)
    # Firebase account this user signs in with (null for legacy email/password accounts)
    firebase_uid = Column(String, unique=True, index=True, nullable=True)
    auth_provider = Column(String, default="legacy", nullable=False)  # legacy|password|google.com|phone
    password_hash = Column(String, nullable=True)  # only legacy accounts have a local password
    preferred_language = Column(String, default="hindi")
    fcm_token = Column(String, nullable=True)
    is_online = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Security fields
    token_version = Column(Integer, default=0, nullable=False)          # incremented on logout to invalidate all old tokens
    failed_login_attempts = Column(Integer, default=0, nullable=False)  # brute-force counter
    locked_until = Column(DateTime(timezone=True), nullable=True)       # set for 15 min after 5 failures
    # Set to suspend an abusive account: every request and call from it is refused at once
    disabled_at = Column(DateTime(timezone=True), nullable=True)
    disabled_reason = Column(String(300), nullable=True)   # why (admin panel); never shown to the user

    # For the admin panel: when the app was last connected, and which app version / phone it runs
    last_seen_at = Column(DateTime(timezone=True), nullable=True)
    app_info = Column(String(120), nullable=True)          # e.g. "1.4 (5); Android 13; vivo V2146"
    # Terms + Privacy Policy version this person last accepted (legal.CONSENT_VERSION), and when.
    # Accepting again once a year doubles as the yearly reminder the IT Rules 2021 ask for.
    consent_version = Column(String(40), nullable=True)
    consent_at = Column(DateTime(timezone=True), nullable=True)

    # Minutes (wallet.py): what is left, in seconds. Only ever changed together with a WalletEntry.
    balance_seconds = Column(Integer, default=0, server_default="0", nullable=False)
    # When this account got its free minutes (once per account, and once per mobile number)
    free_minutes_at = Column(DateTime(timezone=True), nullable=True)


class PendingCall(Base):
    __tablename__ = "pending_calls"

    id = Column(Integer, primary_key=True, index=True)
    room_id = Column(String, nullable=False, index=True)
    caller_id = Column(Integer, nullable=False)
    caller_name = Column(String, nullable=False)
    caller_language = Column(String, nullable=False)
    callee_id = Column(Integer, nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    answered = Column(Boolean, default=False)
    # Set when it stopped ringing without being answered: declined, caller hung up, or no answer
    ended_at = Column(DateTime(timezone=True), nullable=True)


class CallRecord(Base):
    __tablename__ = "call_records"

    id = Column(Integer, primary_key=True, index=True)
    room_id = Column(String, nullable=False, index=True)
    caller_id = Column(Integer, nullable=False, index=True)   # 0 once that account is deleted
    callee_id = Column(Integer, nullable=False, index=True)
    caller_name = Column(String, nullable=False)
    callee_name = Column(String, nullable=False)
    caller_language = Column(String, nullable=False)
    callee_language = Column(String, nullable=False)
    duration_seconds = Column(Integer, default=0)
    status = Column(String, default="completed")   # completed | missed | timeout
    started_at = Column(DateTime(timezone=True), server_default=func.now())
    ended_at = Column(DateTime(timezone=True), nullable=True)


class BlockedUser(Base):
    __tablename__ = "blocked_users"

    id = Column(Integer, primary_key=True, index=True)
    blocker_id = Column(Integer, nullable=False, index=True)   # user who did the blocking
    blocked_phone = Column(String, nullable=False)             # phone number that is blocked
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("uq_blocked_users_blocker_phone", "blocker_id", "blocked_phone", unique=True),
    )


class WalletEntry(Base):
    """One change to someone's minutes: free minutes, a purchase, or a call (one row per call)."""
    __tablename__ = "wallet_entries"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, nullable=False, index=True)
    kind = Column(String(16), nullable=False)        # free | purchase | call | test | adjustment
    seconds = Column(Integer, nullable=False)        # + added, − used
    # purchase: "gp:" + SHA-256 of the Google Play purchase token (so one purchase counts once)
    # call: the room id (a call keeps one row that grows as the call goes on)
    ref = Column(String(80), nullable=True)
    label = Column(String(120), nullable=False)      # what the app shows: "Call to Priya", "Bought 30 minutes"
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("uq_wallet_entries_kind_ref", "kind", "ref", unique=True),
    )


class FreeMinutesClaim(Base):
    """Mobile numbers that have had their free minutes, kept after an account is deleted so that
    deleting and signing up again doesn't give another free batch. Holds a hash, not the number."""
    __tablename__ = "free_minutes_claims"

    phone_hash = Column(String(64), primary_key=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Report(Base):
    """Someone reported the person they had a call with (abuse, spam, scam …). Admins work through
    these in the admin panel. One open report per reporter and person: reporting again adds to it."""
    __tablename__ = "reports"

    id = Column(Integer, primary_key=True)
    reporter_id = Column(Integer, nullable=False, index=True)   # 0 once that account is deleted
    reported_id = Column(Integer, nullable=False, index=True)
    room_id = Column(String(64), nullable=True)                 # the call it is about
    reason = Column(String(24), nullable=False)                 # abuse | spam | scam | sexual | other
    details = Column(String(500), nullable=True)
    status = Column(String(16), nullable=False, default="open", server_default="open", index=True)  # open | resolved | dismissed
    action = Column(String(24), nullable=True)                  # what the admin did: none | suspended | deleted
    admin_note = Column(String(500), nullable=True)
    handled_by = Column(String(254), nullable=True)             # admin's email
    handled_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class AdminAction(Base):
    """Everything an admin changed, and why: the audit log in the admin panel."""
    __tablename__ = "admin_actions"

    id = Column(Integer, primary_key=True)
    admin_email = Column(String(254), nullable=False)
    action = Column(String(40), nullable=False)        # suspend | unsuspend | minutes | delete | end_call | report …
    target_user_id = Column(Integer, nullable=True, index=True)
    details = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class ConsentRecord(Base):
    """Proof of consent (DPDP Act s.6(10): the business must be able to show it): who accepted
    which version of the Terms and Privacy Policy, confirmed they are 18 or older, and when."""
    __tablename__ = "consent_records"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, nullable=False, index=True)
    version = Column(String(40), nullable=False)
    age_confirmed = Column(Boolean, nullable=False, default=False)
    language = Column(String(8), nullable=True)        # language the notice was shown in
    source = Column(String(16), nullable=True)         # android | web
    app_info = Column(String(120), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Grievance(Base):
    """A complaint to the Grievance Officer (IT Rules 2021 rule 3(2), DPDP Act s.13, Consumer
    Protection (E-Commerce) Rules 2020): from the website or the app, signed in or not.
    Acknowledged at once with a ticket number; due_at is the deadline to resolve it."""
    __tablename__ = "grievances"

    id = Column(Integer, primary_key=True)
    ticket = Column(String(16), nullable=False, unique=True)
    user_id = Column(Integer, nullable=True, index=True)
    name = Column(String(100), nullable=False)
    email = Column(String(254), nullable=True)
    phone = Column(String(32), nullable=True)
    category = Column(String(24), nullable=False)
    description = Column(String(3000), nullable=False)
    status = Column(String(16), nullable=False, default="open", index=True)   # open | in_progress | resolved | rejected
    response = Column(String(3000), nullable=True)     # the answer, shown to the person on the status page
    source = Column(String(16), nullable=True)         # web | android
    handled_by = Column(String(254), nullable=True)
    due_at = Column(DateTime(timezone=True), nullable=False, index=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class DeletedAccount(Base):
    """What is kept of a deleted account, and only for 180 days (IT Rules 2021 rule 3(1)(h) asks
    intermediaries to keep registration details that long, e.g. for police requests). Removed
    automatically after purge_after (see accounts.purge_expired)."""
    __tablename__ = "deleted_accounts"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, nullable=False)
    name = Column(String(100), nullable=True)
    email = Column(String(254), nullable=True)
    phone = Column(String(32), nullable=True, index=True)
    firebase_uid = Column(String(128), nullable=True)
    registered_at = Column(DateTime(timezone=True), nullable=True)
    deleted_by = Column(String(260), nullable=False)   # "user" or "admin:<email>"
    deleted_at = Column(DateTime(timezone=True), server_default=func.now())
    purge_after = Column(DateTime(timezone=True), nullable=False, index=True)
