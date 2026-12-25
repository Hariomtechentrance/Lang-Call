"""Firebase Authentication — verifies the ID token the app gets after the user signs in.

Firebase handles every sign-in method for us:
  • email + password (with email verification and "forgot password" emails)
  • Google ("Continue with Google")
  • mobile number + SMS OTP
The app sends the resulting Firebase ID token to POST /auth/firebase; we verify it here and
then issue our own LangCall token, so the rest of the backend keeps one authorisation model.

Configuration (environment variables):
  FIREBASE_PROJECT_ID         — the Firebase project id (required in production)
  FIREBASE_AUTH_EMULATOR_HOST — e.g. "localhost:9099" for local testing with the Auth emulator
Verifying ID tokens only needs the project id (Google's public signing keys are fetched
automatically), so no service-account secret has to be deployed.
"""
import logging
import os
from dataclasses import dataclass
from typing import Optional

import firebase_admin
from firebase_admin import auth as fb_auth
from firebase_admin import credentials

logger = logging.getLogger(__name__)

_app: Optional[firebase_admin.App] = None


class FirebaseNotConfigured(Exception):
    pass


class InvalidFirebaseToken(Exception):
    pass


@dataclass
class FirebaseIdentity:
    uid: str
    provider: str                 # "password" | "google.com" | "phone"
    email: Optional[str]
    email_verified: bool
    phone: Optional[str]          # E.164, only present when verified by SMS OTP
    name: Optional[str]


def _get_app() -> firebase_admin.App:
    global _app
    if _app is not None:
        return _app
    project_id = os.getenv("FIREBASE_PROJECT_ID")
    if os.getenv("FIREBASE_AUTH_EMULATOR_HOST") and not project_id:
        project_id = "demo-langcall"
    if not project_id:
        raise FirebaseNotConfigured("FIREBASE_PROJECT_ID is not set")

    class _NoCredential(credentials.Base):
        """Token verification needs no secret; this stops the SDK hunting for one."""
        def get_credential(self):
            return None

    _app = firebase_admin.initialize_app(_NoCredential(), {"projectId": project_id}, name="langcall")
    logger.info(f"Firebase initialised for project {project_id}"
                + (" (emulator)" if os.getenv("FIREBASE_AUTH_EMULATOR_HOST") else ""))
    return _app


def verify_id_token(id_token: str) -> FirebaseIdentity:
    app = _get_app()
    try:
        claims = fb_auth.verify_id_token(id_token, app=app, clock_skew_seconds=10)
    except Exception as e:  # expired, wrong project, bad signature, malformed …
        raise InvalidFirebaseToken(str(e)) from e

    fb = claims.get("firebase", {})
    return FirebaseIdentity(
        uid=claims["uid"],
        provider=fb.get("sign_in_provider", "unknown"),
        email=(claims.get("email") or None),
        email_verified=bool(claims.get("email_verified", False)),
        phone=claims.get("phone_number") or None,
        name=claims.get("name") or None,
    )
