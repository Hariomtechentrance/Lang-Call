from typing import Optional
from pydantic import BaseModel, EmailStr, Field, field_validator
from datetime import datetime


class UserRegister(BaseModel):
    name: str
    email: EmailStr
    phone: Optional[str] = None
    password: str
    preferred_language: str = "hindi"

    @field_validator("name")
    @classmethod
    def name_not_empty(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Name must be at least 2 characters")
        return v

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        if not any(c.isdigit() for c in v):
            raise ValueError("Password must contain at least one number")
        if not any(c.isalpha() for c in v):
            raise ValueError("Password must contain at least one letter")
        return v


class UserLogin(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class UserResponse(BaseModel):
    id: int
    name: str
    email: Optional[str]
    phone: Optional[str]
    phone_verified: bool = False
    auth_provider: str = "legacy"
    preferred_language: str
    created_at: datetime
    balance_seconds: int = 0      # minutes left, in seconds (calls you make use them)
    # Must accept the current Terms + Privacy Policy before calling (the app shows its consent
    # screen); consent_reminder = accepted over a year ago: show the yearly reminder
    needs_consent: bool = False
    consent_reminder: bool = False
    # Calls reach this phone by push message (push.py), so the app needn't keep a background
    # connection open (its foreground service) just to hear them
    push_ready: bool = False

    model_config = {"from_attributes": True}


class PublicUserResponse(BaseModel):
    """What one user may see about another: enough to call them, never their email or number."""
    id: int
    name: str
    preferred_language: str

    model_config = {"from_attributes": True}


class FirebaseLoginRequest(BaseModel):
    """Sent by the app right after any Firebase sign-in (email, Google or phone OTP)."""
    id_token: str = Field(max_length=8192)
    name: Optional[str] = Field(default=None, max_length=200)                # for a brand-new account (cut to 60)
    preferred_language: Optional[str] = Field(default=None, max_length=20)   # for a brand-new account
    existing_only: bool = False   # the website's delete-account page: never create an account (404)


class FirebaseLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse
    is_new_user: bool = False
    needs_profile: bool = False   # app should ask for name / language
    needs_phone: bool = False     # app should ask the user to verify a mobile number


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class UpdateProfileRequest(BaseModel):
    name: Optional[str] = Field(default=None, max_length=100)
    preferred_language: Optional[str] = Field(default=None, max_length=20)
    phone: Optional[str] = Field(default=None, max_length=32)   # Firebase accounts: rejected, numbers need an OTP
    fcm_token: Optional[str] = Field(default=None, max_length=4096)


class InitiateCallRequest(BaseModel):
    callee_phone: str = Field(max_length=32)      # phone number of person to call
    caller_language: str = Field(max_length=20)   # language the caller speaks


class CallResponse(BaseModel):
    room_id: str
    callee_name: str
    callee_language: str
    message: str


class CallRecordRequest(BaseModel):
    room_id: str = Field(max_length=64)
    caller_id: int
    callee_id: int
    # Names and languages are taken from the server's own records; these are kept for old apps
    caller_name: str = Field(max_length=200)
    callee_name: str = Field(max_length=200)
    caller_language: str = Field(max_length=20)
    callee_language: str = Field(max_length=20)
    duration_seconds: int = 0
    status: str = Field(default="completed", max_length=20)   # completed | missed | timeout | declined


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def new_password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("New password must be at least 8 characters")
        if not any(c.isdigit() for c in v):
            raise ValueError("New password must contain at least one number")
        if not any(c.isalpha() for c in v):
            raise ValueError("New password must contain at least one letter")
        return v


class PlayPurchaseRequest(BaseModel):
    """A Google Play purchase the app just made (or found unfinished): checked with Google first."""
    product_id: str = Field(max_length=140)
    purchase_token: str = Field(min_length=10, max_length=4096)


class TestCreditRequest(BaseModel):
    minutes: int = Field(default=10, ge=1, le=120)


class ReportRequest(BaseModel):
    """Report the other person on a call: abuse | spam | scam | sexual | other."""
    room_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(max_length=24)
    details: Optional[str] = Field(default=None, max_length=500)
    block: bool = False


class ConsentRequest(BaseModel):
    """Accepting the Terms of Use and Privacy Policy (legal.CONSENT_VERSION) and confirming 18+."""
    version: str = Field(max_length=40)
    age_confirmed: bool = False
    language: Optional[str] = Field(default=None, max_length=8)


class GrievanceRequest(BaseModel):
    """A complaint to the Grievance Officer (from the app; the website posts a form instead)."""
    name: Optional[str] = Field(default=None, max_length=100)
    email: Optional[str] = Field(default=None, max_length=254)
    phone: Optional[str] = Field(default=None, max_length=32)
    category: str = Field(max_length=24)
    description: str = Field(max_length=3000)


# ── Admin panel ─────────────────────────────────────────────────
class AdminSessionRequest(BaseModel):
    id_token: str = Field(min_length=10, max_length=8192)


class AdminReason(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class AdminMinutes(BaseModel):
    minutes: int = Field(ge=-100000, le=100000)   # + adds, − takes away
    reason: str = Field(min_length=3, max_length=300)


class AdminGrievanceUpdate(BaseModel):
    status: str = Field(pattern="^(open|in_progress|resolved|rejected)$")
    response: Optional[str] = Field(default=None, max_length=3000)


class AdminReportDecision(BaseModel):
    status: str = Field(pattern="^(resolved|dismissed)$")
    suspend: bool = False     # also suspend the reported person (and close their other open reports)
    note: Optional[str] = Field(default=None, max_length=500)
