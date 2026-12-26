"""Minutes: free minutes once per number, the caller pays per second, packs bought on Google Play."""
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import config
import main
import models
import play_billing
import wallet
from database import SessionLocal
from tests.test_production import auth, call, legacy_user, next_event, rand_phone, set_user

client = TestClient(main.app)
BACKEND = Path(__file__).resolve().parent.parent
FREE = config.FREE_MINUTES * 60


def balance(user) -> int:
    r = client.get("/wallet", headers=auth(user["access_token"]))
    assert r.status_code == 200, r.text
    return r.json()["balance_seconds"]


def set_balance(user, seconds):
    # free_minutes_at set too, or the free minutes would be added on top
    set_user(user["user"]["id"], balance_seconds=seconds, free_minutes_at=datetime.now(timezone.utc))


def connect(room, user, language="hindi"):
    ws = client.websocket_connect(f"/ws/{room}", headers=auth(user["access_token"]))
    ws.__enter__()
    ws.send_text(f'{{"language": "{language}"}}')
    assert ws.receive_json()["type"] == "joined"
    return ws


# ── free minutes ────────────────────────────────────────────────
def test_new_number_gets_free_minutes_shown_everywhere():
    a = legacy_user(phone=rand_phone())
    me = client.get("/users/me", headers=auth(a["access_token"])).json()
    assert me["balance_seconds"] == FREE
    w = client.get("/wallet", headers=auth(a["access_token"])).json()
    assert w["balance_seconds"] == FREE and w["free_minutes"] == config.FREE_MINUTES
    assert [(h["kind"], h["seconds"]) for h in w["history"]] == [("free", FREE)]
    assert {p["product_id"] for p in w["packs"]} == set(config.MINUTE_PACKS)
    assert w["play_account_id"] == wallet.play_account_id(a["user"]["id"])


def test_deleting_the_account_and_signing_up_again_gives_no_new_free_minutes():
    phone = rand_phone()
    a = legacy_user(phone=phone)
    assert balance(a) == FREE
    assert client.delete("/users/me", headers=auth(a["access_token"])).status_code == 204
    with SessionLocal() as db:   # the account's minutes went with it
        assert db.query(models.WalletEntry).filter(models.WalletEntry.user_id == a["user"]["id"]).count() == 0
    again = legacy_user(phone=phone)
    assert balance(again) == 0


def test_changing_number_gives_no_more_free_minutes():
    a = legacy_user(phone=rand_phone())
    assert balance(a) == FREE
    set_user(a["user"]["id"], phone=rand_phone())
    assert balance(a) == FREE


def test_free_minutes_wait_for_a_mobile_number():
    a = legacy_user()
    assert balance(a) == 0
    set_user(a["user"]["id"], phone=rand_phone())
    assert balance(a) == FREE


# ── who can call ────────────────────────────────────────────────
def test_caller_without_minutes_is_asked_to_buy_but_can_still_be_called():
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    set_balance(a, 0)
    r = client.post("/call/initiate", json={"callee_phone": b["user"]["phone"], "caller_language": "hindi"},
                    headers=auth(a["access_token"]))
    assert r.status_code == 402 and "Buy more" in r.json()["detail"]
    call(b, a)     # answering is free: a can still be called


def test_calls_are_free_when_billing_is_off(monkeypatch):
    monkeypatch.setattr(config, "BILLING_ENABLED", False)
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    set_balance(a, 0)
    call(a, b)


# ── paying for calls ────────────────────────────────────────────
def test_caller_pays_per_second_only_while_both_are_connected():
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    assert balance(a) == FREE and balance(b) == FREE
    room = call(a, b)
    wa = connect(room, a)
    time.sleep(1.5)                       # still ringing: free
    wb = connect(room, b, "tamil")
    assert next_event(wa)["type"] == "peer_joined"
    minutes = wa.receive_json()           # the caller sees what is left
    assert minutes["type"] == "minutes" and minutes["seconds_left"] == FREE
    time.sleep(2.2)
    wb.__exit__(None, None, None)
    wa.__exit__(None, None, None)
    time.sleep(0.3)
    used = FREE - balance(a)
    assert 2 <= used <= 3, used
    assert balance(b) == FREE             # the person called pays nothing
    w = client.get("/wallet", headers=auth(a["access_token"])).json()
    assert w["history"][0]["kind"] == "call" and w["history"][0]["seconds"] == -used
    assert w["history"][0]["label"] == f"Call to {b['user']['name']}"


def test_call_ends_when_the_callers_minutes_run_out():
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    set_balance(a, 3)
    room = call(a, b)
    wa = connect(room, a)
    wb = connect(room, b, "tamil")
    assert wa.receive_json()["type"] == "peer_joined"
    assert wa.receive_json() == {"type": "minutes", "seconds_left": 3}
    low = wa.receive_json()
    assert low["type"] == "minutes_low" and "3 seconds left" in low["msg"]
    started = time.monotonic()
    ended = next_event(wa)
    assert ended["type"] == "call_ended" and ended["reason"] == "out_of_minutes"
    assert "used all your minutes" in ended["msg"]
    assert 2 <= time.monotonic() - started <= 5
    other = next_event(wb)
    assert other["reason"] == "out_of_minutes" and a["user"]["name"] in other["msg"]
    wa.__exit__(None, None, None)
    wb.__exit__(None, None, None)
    assert balance(a) == 0
    r = client.post("/call/initiate", json={"callee_phone": b["user"]["phone"], "caller_language": "hindi"},
                    headers=auth(a["access_token"]))
    assert r.status_code == 402


def test_call_meter_counts_only_connected_time(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(wallet.time, "monotonic", lambda: now[0])
    m = wallet.CallMeter(1, "Call")
    m.update(True)
    now[0] += 10.6
    assert m.take() == 10                 # the fraction waits for the next charge
    m.update(False)                       # someone dropped off for 30 s
    now[0] += 30
    m.update(True)
    now[0] += 5
    m.give_back(4)                        # a charge that couldn't be saved
    assert m.take(everything=True) == 10  # 0.6 + 5 + 4, rounded


# ── buying minutes on Google Play ──────────────────────────────
@pytest.fixture
def google(monkeypatch):
    """Stands in for Google's purchase check. Set .answer to what Google would say."""
    class Google:
        answer = None
        asked = 0
        consumed = []
    g = Google()

    def fetch(product_id, token):
        g.asked += 1
        if isinstance(g.answer, Exception):
            raise g.answer
        return g.answer
    monkeypatch.setattr(config, "GOOGLE_PLAY_SERVICE_ACCOUNT", '{"type": "service_account"}')
    monkeypatch.setattr(play_billing, "_fetch", fetch)
    monkeypatch.setattr(play_billing, "consume", lambda product, token: g.consumed.append(token) or True)
    return g


def paid(user, **extra):
    return 200, {"purchaseState": 0, "orderId": "GPA.1234-5678", "quantity": 1,
                 "obfuscatedExternalAccountId": wallet.play_account_id(user["user"]["id"]), **extra}


def buy(user, product="minutes_30", token=None):
    token = token or f"token-{uuid.uuid4().hex}"
    return client.post("/wallet/google-play", json={"product_id": product, "purchase_token": token},
                       headers=auth(user["access_token"]))


def test_google_play_purchase_adds_minutes_exactly_once(google):
    a = legacy_user(phone=rand_phone())
    google.answer = paid(a)
    token = f"token-{uuid.uuid4().hex}"
    r = buy(a, token=token)
    assert r.status_code == 200, r.text
    assert r.json()["added_seconds"] == 30 * 60 and r.json()["balance_seconds"] == FREE + 30 * 60
    assert r.json()["purchases_enabled"] is True
    again = buy(a, token=token)           # the app sends it again (e.g. it closed before hearing back)
    assert again.status_code == 200 and again.json()["already_added"] is True
    assert balance(a) == FREE + 30 * 60 and google.asked == 1
    # marked used at Google (again on the repeat, in case that failed), so it can't be refunded later
    assert google.consumed == [token, token]
    assert client.get("/wallet", headers=auth(a["access_token"])).json()["history"][0]["label"] == "Bought 30 minutes"
    b = legacy_user(phone=rand_phone())   # someone else can't reuse the same purchase
    assert buy(b, token=token).status_code == 409


def test_google_play_purchase_is_refused_unless_paid_by_this_account(google):
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    google.answer = paid(b)
    assert buy(a, token="t-other-account-123-" + uuid.uuid4().hex).status_code == 400
    google.answer = paid(a, purchaseState=1)
    r = buy(a, token="t-cancelled-1234567-" + uuid.uuid4().hex)
    assert r.status_code == 400 and "cancelled" in r.json()["detail"]
    google.answer = (404, {"error": {"code": 404}})
    assert buy(a, token="t-made-up-12345678-" + uuid.uuid4().hex).status_code == 400
    assert buy(a, product="minutes_9999", token="t-no-such-pack-123-" + uuid.uuid4().hex).status_code == 400
    assert balance(a) == FREE


def test_pending_and_unreachable_google_add_nothing_yet(google):
    a = legacy_user(phone=rand_phone())
    google.answer = paid(a, purchaseState=2)
    token = f"t-pending-{uuid.uuid4().hex}"
    r = buy(a, token=token)
    assert r.status_code == 202 and r.json()["pending"] is True
    google.answer = play_billing.Unavailable()
    assert buy(a, token=token).status_code == 503
    google.answer = paid(a)               # it went through: now it counts
    assert buy(a, token=token).json()["added_seconds"] == 30 * 60


def test_bought_quantity_multiplies_the_pack(google):
    a = legacy_user(phone=rand_phone())
    google.answer = paid(a, quantity=3, purchaseType=0)
    r = buy(a, product="minutes_120", token="t-three-packs-1234-" + uuid.uuid4().hex)
    assert r.json()["added_seconds"] == 3 * 120 * 60
    assert r.json()["history"][0]["label"] == "Bought 360 minutes (test purchase)"


def test_purchases_wait_for_the_google_play_key(monkeypatch):
    monkeypatch.setattr(config, "GOOGLE_PLAY_SERVICE_ACCOUNT", "")
    a = legacy_user(phone=rand_phone())
    assert client.get("/wallet", headers=auth(a["access_token"])).json()["purchases_enabled"] is False
    assert buy(a).status_code == 503


# ── test top-ups (development only) ─────────────────────────────
def test_test_top_up_only_where_allowed(monkeypatch):
    a = legacy_user(phone=rand_phone())
    r = client.post("/wallet/test-credit", json={"minutes": 5}, headers=auth(a["access_token"]))
    assert r.status_code == 200 and r.json()["balance_seconds"] == FREE + 300
    monkeypatch.setattr(config, "WALLET_TEST_CREDITS", False)
    r = client.post("/wallet/test-credit", json={"minutes": 5}, headers=auth(a["access_token"]))
    assert r.status_code == 404


def _boot(env: dict) -> subprocess.CompletedProcess:
    clean = {k: v for k, v in os.environ.items()
             if k not in ("SECRET_KEY", "DATABASE_URL", "FIREBASE_PROJECT_ID", "FIREBASE_AUTH_EMULATOR_HOST",
                          "APP_ENV", "RENDER", "WALLET_TEST_CREDITS", "GOOGLE_PLAY_SERVICE_ACCOUNT")}
    good = {"APP_ENV": "production", "SECRET_KEY": "x" * 40, "DATABASE_URL": "postgresql://u@h/db",
            "FIREBASE_PROJECT_ID": "langcall-prod"}
    return subprocess.run([sys.executable, "-c", "import config; print('started')"], cwd=BACKEND,
                          env={**clean, **good, **env}, capture_output=True, text=True, timeout=60)


def test_production_refuses_free_top_ups_and_a_broken_play_key():
    r = _boot({"WALLET_TEST_CREDITS": "true"})
    assert r.returncode != 0 and "WALLET_TEST_CREDITS" in r.stderr
    r = _boot({"GOOGLE_PLAY_SERVICE_ACCOUNT": '{"type": "authorized_user"}'})
    assert r.returncode != 0 and "GOOGLE_PLAY_SERVICE_ACCOUNT" in r.stderr
    r = _boot({"MINUTE_PACKS": "Minutes 30"})
    assert r.returncode != 0 and "MINUTE_PACKS" in r.stderr
