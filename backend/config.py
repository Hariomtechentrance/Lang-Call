"""All server settings, read once from environment variables.

Production is detected from APP_ENV=production, or automatically on Render (which sets RENDER).
In production the server refuses to start with a setting that would be unsafe or broken, and
says which one, rather than half-working (e.g. no sign-in) or running insecurely.

Variables (all optional in development):
  APP_ENV                     development | production
  SECRET_KEY                  signs LangCall session tokens. Production: required, 32+ chars
  DATABASE_URL                PostgreSQL in production; SQLite file in development
  FIREBASE_PROJECT_ID         Firebase project whose sign-ins are trusted. Production: required
  FIREBASE_AUTH_EMULATOR_HOST local sign-in emulator. Production: must NOT be set
  REDIS_URL                   shared rate limits (survive restarts). Without it: in-memory
  SENTRY_DSN                  error reporting to Sentry
  CORS_ORIGINS                comma-separated browser origins allowed to call the API (none by default)
  CLIENT_IP_HEADER            header(s) the hosting's edge sets to the caller's real IP, for per-IP limits.
                              Default on Render: cf-connecting-ip,true-client-ip (Cloudflare). Elsewhere: none
  ALLOW_LEGACY_PASSWORD_AUTH  old email+password endpoints. Default: on in development, off in production
  LOG_TRANSCRIPTS             write what people say on calls to the log. Default: on in development only
  ENABLE_DOCS                 /docs API explorer. Default: on in development only
  PIPELINE_WORKERS            threads for speech/translation work (default 32)
  MAX_CALL_MINUTES            longest allowed call (default 60)
  DB_POOL_SIZE, DB_MAX_OVERFLOW  database connection pool (default 5 + 10)

Admin panel (see admin.py; /admin on this server):
  ADMIN_EMAILS                comma-separated email addresses that may sign in to the admin panel.
                              Empty: the admin panel is off
  FIREBASE_WEB_API_KEY        the Firebase project's Web API key (Project settings → General), for
                              the admin panel's sign-in page. Not a secret: every web app ships it
  FIREBASE_AUTH_DOMAIN        default <FIREBASE_PROJECT_ID>.firebaseapp.com
  ADMIN_SESSION_HOURS         how long an admin stays signed in (default 12)

Your business, shown on the public pages (privacy policy, terms, grievance officer …; see site.py).
Indian law requires these to be real (IT Rules 2021 rule 3(2), Consumer Protection (E-Commerce)
Rules 2020, DPDP Act). Until they are set, the pages show a highlighted "[to be filled]" instead and
the admin panel's launch checklist lists what is missing:
  COMPANY_NAME                registered legal name, e.g. "Techentrance Private Limited"
  COMPANY_ADDRESS             registered office address (one line)
  COMPANY_CITY                city whose courts handle disputes (default Bengaluru)
  SUPPORT_EMAIL               customer-care email
  SUPPORT_PHONE               customer-care phone (optional)
  GRIEVANCE_OFFICER_NAME      the Grievance Officer (a named person resident in India)
  GRIEVANCE_OFFICER_TITLE     their designation (default "Grievance Officer")
  GRIEVANCE_EMAIL             where complaints go (default SUPPORT_EMAIL)
  PUBLIC_URL                  this server's public address, e.g. https://langcall.in (for links)
  PLAY_STORE_URL              the app's Google Play page, once it is live (optional)
  DATA_LOCATION               where the server and database run, for the Privacy Policy
                              (default Singapore, Render's region nearest India)

Incoming calls by push notification (Firebase Cloud Messaging; see push.py):
  FIREBASE_SERVICE_ACCOUNT    a Firebase service-account key (the JSON itself, or a path to it).
                              Without it, phones get calls only over their open connection

Minutes (see wallet.py):
  BILLING_ENABLED             calls use the caller's minutes (default on). Off: calls are free
  FREE_MINUTES                given once per mobile number (default 10)
  MINUTE_PACKS                Google Play product id → minutes, e.g. "minutes_30:30,minutes_120:120"
  GOOGLE_PLAY_PACKAGE         the app's package name on Google Play
  GOOGLE_PLAY_SERVICE_ACCOUNT service-account key (the JSON itself, or a path to it) that may read
                              this app's orders. Without it nobody can buy minutes
  WALLET_TEST_CREDITS         free "test top-up" button for debug builds. Development only
"""
import json
import re
import logging
import os
import sys

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        sys.exit(f"FATAL: {name} must be a whole number")


APP_ENV = (os.getenv("APP_ENV") or ("production" if os.getenv("RENDER") else "development")).strip().lower()
IS_PRODUCTION = APP_ENV == "production"

SECRET_KEY = os.getenv("SECRET_KEY", "")

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./langcall.db")
# Render and Heroku hand out "postgres://..." but SQLAlchemy needs "postgresql://..."
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
IS_SQLITE = DATABASE_URL.startswith("sqlite")
DB_POOL_SIZE = _int("DB_POOL_SIZE", 5)
DB_MAX_OVERFLOW = _int("DB_MAX_OVERFLOW", 10)

FIREBASE_PROJECT_ID = os.getenv("FIREBASE_PROJECT_ID", "")
FIREBASE_AUTH_EMULATOR_HOST = os.getenv("FIREBASE_AUTH_EMULATOR_HOST", "")

REDIS_URL = os.getenv("REDIS_URL", "")
SENTRY_DSN = os.getenv("SENTRY_DSN", "")
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
# X-Forwarded-For can't be trusted for per-IP limits on Render: its proxy keeps whatever the caller
# sent and only adds to it, so anyone could dodge a limit with a made-up address. Render sits behind
# Cloudflare, which sets these headers itself (overwriting any the caller sent).
CLIENT_IP_HEADERS = [h.strip().lower() for h in os.getenv(
    "CLIENT_IP_HEADER", "cf-connecting-ip,true-client-ip" if os.getenv("RENDER") else "").split(",") if h.strip()]

ALLOW_LEGACY_PASSWORD_AUTH = _bool("ALLOW_LEGACY_PASSWORD_AUTH", default=not IS_PRODUCTION)
LOG_TRANSCRIPTS = _bool("LOG_TRANSCRIPTS", default=not IS_PRODUCTION)
ENABLE_DOCS = _bool("ENABLE_DOCS", default=not IS_PRODUCTION)

PIPELINE_WORKERS = _int("PIPELINE_WORKERS", 32)
MAX_CALL_MINUTES = _int("MAX_CALL_MINUTES", 60)
RING_TIMEOUT_SECONDS = 45      # caller hears "no answer" after this long
ANSWER_WINDOW_SECONDS = 90     # an incoming call can be answered for this long (allows for slow networks)


def _packs(raw: str) -> dict:
    """"minutes_30:30,minutes_120:120" → {"minutes_30": 30, "minutes_120": 120}"""
    packs = {}
    for item in filter(None, (p.strip() for p in raw.split(","))):
        product, _, minutes = item.partition(":")
        product = product.strip()
        # Google Play product ids: lowercase letters, digits, "_" and "."
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.]{0,139}", product) or not minutes.strip().isdigit() \
                or int(minutes) <= 0:
            sys.exit(f"FATAL: MINUTE_PACKS item {item!r} must look like product_id:minutes, e.g. minutes_30:30")
        packs[product] = int(minutes)
    return packs


ADMIN_EMAILS = frozenset(e.strip().lower() for e in os.getenv("ADMIN_EMAILS", "").split(",") if e.strip())
FIREBASE_WEB_API_KEY = os.getenv("FIREBASE_WEB_API_KEY", "").strip()
FIREBASE_AUTH_DOMAIN = (os.getenv("FIREBASE_AUTH_DOMAIN", "").strip()
                        or (f"{FIREBASE_PROJECT_ID}.firebaseapp.com" if FIREBASE_PROJECT_ID else ""))
ADMIN_SESSION_HOURS = _int("ADMIN_SESSION_HOURS", 12)
for _email in ADMIN_EMAILS:
    if not re.fullmatch(r"[^@\s,]+@[^@\s,]+\.[^@\s,]+", _email):
        sys.exit(f"FATAL: ADMIN_EMAILS item {_email!r} isn't an email address")

COMPANY_NAME = os.getenv("COMPANY_NAME", "").strip()
COMPANY_ADDRESS = os.getenv("COMPANY_ADDRESS", "").strip()
COMPANY_CITY = os.getenv("COMPANY_CITY", "").strip() or "Bengaluru"
SUPPORT_EMAIL = os.getenv("SUPPORT_EMAIL", "").strip()
SUPPORT_PHONE = os.getenv("SUPPORT_PHONE", "").strip()
GRIEVANCE_OFFICER_NAME = os.getenv("GRIEVANCE_OFFICER_NAME", "").strip()
GRIEVANCE_OFFICER_TITLE = os.getenv("GRIEVANCE_OFFICER_TITLE", "").strip() or "Grievance Officer"
GRIEVANCE_EMAIL = os.getenv("GRIEVANCE_EMAIL", "").strip() or SUPPORT_EMAIL
PUBLIC_URL = os.getenv("PUBLIC_URL", "").strip().rstrip("/")
PLAY_STORE_URL = os.getenv("PLAY_STORE_URL", "").strip()
# Where the server and database run, as the Privacy Policy states it (cross-border transfer, DPDP s.16)
DATA_LOCATION = os.getenv("DATA_LOCATION", "").strip() or "Singapore"
# People must accept the Terms and Privacy Policy (and confirm they are 18+) before calling.
# Only the test suite turns this off.
REQUIRE_CONSENT = _bool("REQUIRE_CONSENT", True)

FIREBASE_SERVICE_ACCOUNT = os.getenv("FIREBASE_SERVICE_ACCOUNT", "").strip()

BILLING_ENABLED = _bool("BILLING_ENABLED", True)
FREE_MINUTES = _int("FREE_MINUTES", 10)
MINUTE_PACKS = _packs(os.getenv("MINUTE_PACKS", "minutes_30:30,minutes_120:120,minutes_500:500"))
GOOGLE_PLAY_PACKAGE = os.getenv("GOOGLE_PLAY_PACKAGE", "com.techentrance.languageapp")
GOOGLE_PLAY_SERVICE_ACCOUNT = os.getenv("GOOGLE_PLAY_SERVICE_ACCOUNT", "").strip()
WALLET_TEST_CREDITS = _bool("WALLET_TEST_CREDITS", default=not IS_PRODUCTION)
LOW_BALANCE_SECONDS = 60       # the caller is warned when this much is left
BILLING_TICK_SECONDS = 15      # how often a call's minutes are taken off (and the balance re-checked)


def missing_business_details() -> list:
    """The business details the public pages still need (names of the settings)."""
    return [name for name, value in (
        ("COMPANY_NAME", COMPANY_NAME), ("COMPANY_ADDRESS", COMPANY_ADDRESS),
        ("SUPPORT_EMAIL", SUPPORT_EMAIL), ("GRIEVANCE_OFFICER_NAME", GRIEVANCE_OFFICER_NAME),
        ("PUBLIC_URL", PUBLIC_URL)) if not value]


def _json_setting(raw: str) -> dict:
    if not raw:
        return {}
    if raw.startswith("{"):
        return json.loads(raw)
    with open(raw, encoding="utf-8") as f:
        return json.load(f)


def firebase_service_account() -> dict:
    """The Firebase service-account key for push notifications, or {} when it isn't set up."""
    return _json_setting(FIREBASE_SERVICE_ACCOUNT)


def play_service_account() -> dict:
    """The Google Play service-account key, or {} when it isn't set up. Raises if it is unreadable."""
    raw = GOOGLE_PLAY_SERVICE_ACCOUNT
    if not raw:
        return {}
    if raw.startswith("{"):
        return json.loads(raw)
    with open(raw, encoding="utf-8") as f:
        return json.load(f)


_DEV_SECRET = "langcall-local-dev-only-do-not-use-in-prod"


def _check_production() -> None:
    problems = []
    if len(SECRET_KEY) < 32:
        problems.append("SECRET_KEY must be set to a random value of at least 32 characters "
                        "(Render: generateValue: true)")
    if IS_SQLITE:
        problems.append("DATABASE_URL must point to PostgreSQL. SQLite loses data on every deploy")
    if not FIREBASE_PROJECT_ID:
        problems.append("FIREBASE_PROJECT_ID is not set, so nobody could sign in "
                        "(Firebase console → Project settings → Project ID)")
    if FIREBASE_AUTH_EMULATOR_HOST:
        # With this set, firebase-admin accepts UNSIGNED tokens: anyone could sign in as anyone
        problems.append("FIREBASE_AUTH_EMULATOR_HOST is set. It is for local testing only and would "
                        "let anyone forge a sign-in. Remove it")
    if WALLET_TEST_CREDITS:
        problems.append("WALLET_TEST_CREDITS is on. It lets anyone add minutes without paying. Remove it")
    if GOOGLE_PLAY_SERVICE_ACCOUNT:
        try:
            key = play_service_account()
            if key.get("type") != "service_account" or "private_key" not in key:
                raise ValueError("not a service-account key")
        except (OSError, ValueError) as e:
            problems.append(f"GOOGLE_PLAY_SERVICE_ACCOUNT can't be read as a service-account JSON key ({e})")
    if FIREBASE_SERVICE_ACCOUNT:
        try:
            key = firebase_service_account()
            if key.get("type") != "service_account" or "private_key" not in key:
                raise ValueError("not a service-account key")
        except (OSError, ValueError) as e:
            problems.append(f"FIREBASE_SERVICE_ACCOUNT can't be read as a service-account JSON key ({e})")
    if not REQUIRE_CONSENT:
        problems.append("REQUIRE_CONSENT is off. People must accept the Terms and Privacy Policy. Remove it")
    if problems:
        sys.exit("FATAL: unsafe production settings:\n  - " + "\n  - ".join(problems))


if IS_PRODUCTION:
    _check_production()
elif not SECRET_KEY:
    SECRET_KEY = _DEV_SECRET
