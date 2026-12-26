"""Test setup: a throwaway SQLite database and the Firebase Auth emulator.

Run the emulator first (needs the Firebase CLI):
    firebase emulators:start --only auth --project demo-langcall
then:
    pytest -q
Tests that need the emulator are skipped when it is not running.
"""
import os
import pathlib
import sys
import tempfile

_db = tempfile.NamedTemporaryFile(prefix="langcall_test_", suffix=".db", delete=False)
os.environ["DATABASE_URL"] = f"sqlite:///{_db.name}"
os.environ.setdefault("FIREBASE_AUTH_EMULATOR_HOST", "localhost:9099")
os.environ.setdefault("FIREBASE_PROJECT_ID", "demo-langcall")
# Most tests make calls without the consent screen; test_legal.py switches it back on
os.environ.setdefault("REQUIRE_CONSENT", "false")

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    """Every test starts with empty rate-limit counters (they all come from one test 'IP')."""
    import ratelimit
    import translate_service
    import tts_service
    ratelimit.limiter.reset()
    translate_service._cache.clear()
    tts_service._cache.clear()
    yield
