"""Tiny client for the Firebase Auth emulator's REST API — does what the Android SDK does."""
import json
import os
import urllib.parse

import requests

HOST = os.environ.get("FIREBASE_AUTH_EMULATOR_HOST", "localhost:9099")
PROJECT = os.environ.get("FIREBASE_PROJECT_ID", "demo-langcall")
API = f"http://{HOST}/identitytoolkit.googleapis.com/v1"
EMU = f"http://{HOST}/emulator/v1/projects/{PROJECT}"
KEY = {"key": "fake-api-key"}


def available() -> bool:
    try:
        return requests.get(f"http://{HOST}/", timeout=2).status_code < 500
    except Exception:
        return False


def _post(path: str, body: dict) -> dict:
    r = requests.post(f"{API}/{path}", params=KEY, json=body, timeout=10)
    data = r.json()
    if r.status_code != 200:
        raise RuntimeError(f"{path}: {data.get('error', {}).get('message', data)}")
    return data


def reset():
    requests.delete(f"{EMU}/accounts", timeout=10)


# ── email + password ────────────────────────────────────────────
def sign_up_email(email: str, password: str) -> dict:
    return _post("accounts:signUp", {"email": email, "password": password, "returnSecureToken": True})


def sign_in_email(email: str, password: str) -> dict:
    return _post("accounts:signInWithPassword", {"email": email, "password": password, "returnSecureToken": True})


def _latest_oob(email: str, request_type: str) -> str:
    codes = requests.get(f"{EMU}/oobCodes", timeout=10).json()["oobCodes"]
    return [c for c in codes if c["email"] == email and c["requestType"] == request_type][-1]["oobCode"]


def verify_email(id_token: str, email: str):
    """Send the verification email, then 'click' the link in it."""
    _post("accounts:sendOobCode", {"requestType": "VERIFY_EMAIL", "idToken": id_token})
    _post("accounts:update", {"oobCode": _latest_oob(email, "VERIFY_EMAIL")})


def forgot_password(email: str, new_password: str):
    """'Forgot password' email, then the user sets a new password from the link."""
    _post("accounts:sendOobCode", {"requestType": "PASSWORD_RESET", "email": email})
    _post("accounts:resetPassword", {"oobCode": _latest_oob(email, "PASSWORD_RESET"), "newPassword": new_password})


# ── Google ──────────────────────────────────────────────────────
def sign_in_google(sub: str, email: str, name: str = "Google User") -> dict:
    fake_google_token = json.dumps({"sub": sub, "email": email, "email_verified": True, "name": name})
    return _post("accounts:signInWithIdp", {
        "postBody": urllib.parse.urlencode({"id_token": fake_google_token, "providerId": "google.com"}),
        "requestUri": "http://localhost", "returnSecureToken": True,
    })


# ── mobile number + SMS OTP ─────────────────────────────────────
def sign_in_phone(phone: str, link_to_id_token: str = None) -> dict:
    session = _post("accounts:sendVerificationCode", {"phoneNumber": phone})["sessionInfo"]
    codes = requests.get(f"{EMU}/verificationCodes", timeout=10).json()["verificationCodes"]
    code = [c for c in codes if c["sessionInfo"] == session][-1]["code"]
    body = {"sessionInfo": session, "code": code}
    if link_to_id_token:
        body["idToken"] = link_to_id_token   # attach the number to the signed-in account
    return _post("accounts:signInWithPhoneNumber", body)
