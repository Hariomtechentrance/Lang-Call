"""Incoming calls by push notification (Firebase Cloud Messaging).

Why: on Google Play, an app may not keep a background connection open all day just to wait for
calls (Android 15 stops such "dataSync" services after 6 hours a day, and Play's foreground-service
policy points calling apps to push messages instead). So when a call comes in, the server also
sends a high-priority FCM data message; it wakes the phone, which shows the ringing screen.

Needs FIREBASE_SERVICE_ACCOUNT (config.py). Without it, calls reach a phone only over its open
connection to /notify, as before. The phone registers its FCM token with PUT /users/me/profile.
Messages carry only what the ringing screen shows (caller's name and language, call ids).
"""
import logging
import threading

import config

logger = logging.getLogger("langcall")

_lock = threading.Lock()
_app = None


def enabled() -> bool:
    return bool(config.FIREBASE_SERVICE_ACCOUNT)


def _firebase_app():
    global _app
    with _lock:
        if _app is None:
            import firebase_admin
            from firebase_admin import credentials
            _app = firebase_admin.initialize_app(
                credentials.Certificate(config.firebase_service_account()), name="push")
        return _app


def send(token: str, data: dict, ttl_seconds: int = 60) -> str:
    """Blocking (run it in a thread). Sends a high-priority data message to one phone.
    Returns "sent", "unregistered" (the token is dead: forget it) or "failed"."""
    from firebase_admin import messaging
    message = messaging.Message(
        token=token,
        data={k: "" if v is None else str(v) for k, v in data.items()},
        # A ring is only useful for a minute: don't deliver it hours later when the phone wakes up
        android=messaging.AndroidConfig(priority="high", ttl=ttl_seconds),
    )
    try:
        messaging.send(message, app=_firebase_app())
        return "sent"
    except messaging.UnregisteredError:
        return "unregistered"
    except Exception as e:   # network trouble, bad key …: the open connection may still deliver it
        logger.warning(f"Push message failed ({type(e).__name__}: {e})")
        return "failed"
