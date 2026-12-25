from sqlalchemy import Column, Integer, String, DateTime, Boolean, ForeignKey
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


class PendingCall(Base):
    __tablename__ = "pending_calls"

    id = Column(Integer, primary_key=True, index=True)
    room_id = Column(String, nullable=False)
    caller_id = Column(Integer, nullable=False)
    caller_name = Column(String, nullable=False)
    caller_language = Column(String, nullable=False)
    callee_id = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    answered = Column(Boolean, default=False)


class CallRecord(Base):
    __tablename__ = "call_records"

    id = Column(Integer, primary_key=True, index=True)
    room_id = Column(String, nullable=False, index=True)
    caller_id = Column(Integer, nullable=False)
    callee_id = Column(Integer, nullable=False)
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
