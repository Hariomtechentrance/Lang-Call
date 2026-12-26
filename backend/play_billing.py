"""Checks a Google Play purchase with Google before any minutes are added for it.

The app never decides that something was paid for: it sends the purchase token it got from
Google Play, and this asks Google (Play Developer API, purchases.products.get) whether that
token is a real, completed purchase of that product, made from this LangCall account.

Needs GOOGLE_PLAY_SERVICE_ACCOUNT: a Google Cloud service-account key that has been given access
to the app in Play Console (see docs/GO_LIVE.md, "Selling minutes").
"""
import logging
from typing import Optional
from urllib.parse import quote

import config

logger = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/androidpublisher"
API = ("https://androidpublisher.googleapis.com/androidpublisher/v3/applications/"
       "{package}/purchases/products/{product}/tokens/{token}")
CONSUME = API + ":consume"
TIMEOUT = 10

PURCHASED, CANCELLED, PENDING = 0, 1, 2     # purchaseState


class NotConfigured(Exception):
    """GOOGLE_PLAY_SERVICE_ACCOUNT isn't set: nobody can buy minutes yet."""


class Unavailable(Exception):
    """Google didn't answer properly: the app should try again later (nothing was lost)."""


class Pending(Exception):
    """Paid with a slow method (e.g. some UPI or cash flows): minutes are added once it completes."""


class Rejected(Exception):
    """Not a valid purchase for this account. The message is shown to the user."""


class Purchase:
    def __init__(self, quantity: int, order_id: str, test: bool):
        self.quantity = quantity
        self.order_id = order_id
        self.test = test


_session = None


def _authorized_session():
    global _session
    if _session is None:
        key = config.play_service_account()
        if not key:
            raise NotConfigured()
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2 import service_account
        creds = service_account.Credentials.from_service_account_info(key, scopes=[SCOPE])
        _session = AuthorizedSession(creds)
    return _session


def _url(template: str, product_id: str, token: str) -> str:
    return template.format(package=quote(config.GOOGLE_PLAY_PACKAGE, safe=""), product=quote(product_id, safe=""),
                           token=quote(token, safe=""))


def _fetch(product_id: str, token: str):
    """(status code, JSON body or None) from Google. Separate so tests can stand in for Google."""
    url = _url(API, product_id, token)
    try:
        r = _authorized_session().get(url, timeout=TIMEOUT)
    except NotConfigured:
        raise
    except Exception as e:     # network trouble, or Google refused our key
        logger.error(f"Google Play check failed ({type(e).__name__}: {e})")
        raise Unavailable()
    try:
        body = r.json()
    except ValueError:
        body = None
    return r.status_code, body


def verify(product_id: str, token: str, account_id: str) -> Purchase:
    status, p = _fetch(product_id, token)
    if status in (400, 404, 410):
        raise Rejected("Google Play doesn't recognise this purchase.")
    if status in (401, 403):
        # Our service account lacks access to the app's orders: a set-up problem, not the buyer's
        logger.error(f"Google Play refused the purchase check ({status}): check the service account's "
                     f"access in Play Console → Users and permissions")
        raise Unavailable()
    if status != 200 or not isinstance(p, dict):
        logger.error(f"Google Play purchase check answered {status}")
        raise Unavailable()
    state = p.get("purchaseState")
    if state == PENDING:
        raise Pending()
    if state != PURCHASED:
        raise Rejected("This purchase was cancelled, so no minutes were added.")
    owner: Optional[str] = p.get("obfuscatedExternalAccountId")
    if owner != account_id:
        logger.warning("Google Play purchase sent from a different LangCall account than made it")
        raise Rejected("This purchase was made from a different LangCall account.")
    try:
        quantity = max(1, int(p.get("quantity") or 1))
    except (TypeError, ValueError):
        quantity = 1
    return Purchase(quantity=quantity, order_id=str(p.get("orderId") or ""), test=p.get("purchaseType") == 0)


def consume(product_id: str, token: str) -> bool:
    """Marks the purchase used up at Google, right after its minutes were added. The app does this
    too, but if it never gets to (closed, uninstalled), Google would refund the purchase after
    3 days while the minutes stayed. Best effort: a failure is logged, never shown to the buyer."""
    try:
        r = _authorized_session().post(_url(CONSUME, product_id, token), timeout=TIMEOUT)
        if r.status_code in (200, 204):
            return True
        logger.warning(f"Google Play consume answered {r.status_code}")
    except Exception as e:
        logger.warning(f"Google Play consume failed ({type(e).__name__})")
    return False
