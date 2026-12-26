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
