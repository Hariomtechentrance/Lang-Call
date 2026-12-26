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
  ALLOW_LEGACY_PASSWORD_AUTH  old email+password endpoints. Default: on in development, off in production
  LOG_TRANSCRIPTS             write what people say on calls to the log. Default: on in development only
  ENABLE_DOCS                 /docs API explorer. Default: on in development only
  PIPELINE_WORKERS            threads for speech/translation work (default 32)
  MAX_CALL_MINUTES            longest allowed call (default 60)
  DB_POOL_SIZE, DB_MAX_OVERFLOW  database connection pool (default 5 + 10)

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


BILLING_ENABLED = _bool("BILLING_ENABLED", True)
FREE_MINUTES = _int("FREE_MINUTES", 10)
MINUTE_PACKS = _packs(os.getenv("MINUTE_PACKS", "minutes_30:30,minutes_120:120,minutes_500:500"))
GOOGLE_PLAY_PACKAGE = os.getenv("GOOGLE_PLAY_PACKAGE", "com.techentrance.languageapp")
GOOGLE_PLAY_SERVICE_ACCOUNT = os.getenv("GOOGLE_PLAY_SERVICE_ACCOUNT", "").strip()
WALLET_TEST_CREDITS = _bool("WALLET_TEST_CREDITS", default=not IS_PRODUCTION)
LOW_BALANCE_SECONDS = 60       # the caller is warned when this much is left
BILLING_TICK_SECONDS = 15      # how often a call's minutes are taken off (and the balance re-checked)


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
    if problems:
        sys.exit("FATAL: unsafe production settings:\n  - " + "\n  - ".join(problems))


if IS_PRODUCTION:
    _check_production()
elif not SECRET_KEY:
    SECRET_KEY = _DEV_SECRET
