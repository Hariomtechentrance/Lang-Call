"""Production hardening: authorisation, rate limits, account deletion, suspension, logging, config."""
import logging
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import config
import logging_setup
import main
import models
import ratelimit
from database import SessionLocal

client = TestClient(main.app)
BACKEND = Path(__file__).resolve().parent.parent


def uniq(prefix="u"):
    return f"{prefix}{uuid.uuid4().hex[:8]}"


def rand_phone():
    return "+9198" + str(uuid.uuid4().int)[:8]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def legacy_user(phone=None):
    r = client.post("/auth/register", json={"name": "Test User", "email": f"{uniq()}@example.com",
                                            "phone": phone, "password": "Legacy123", "preferred_language": "hindi"})
    assert r.status_code == 201, r.text
    return r.json()


def call(a, b):
    r = client.post("/call/initiate", json={"callee_phone": b["user"]["phone"], "caller_language": "hindi"},
                    headers=auth(a["access_token"]))
    assert r.status_code == 200, r.text
    return r.json()["room_id"]


def next_event(ws):
    """The next message that isn't a minutes update (the caller gets those all through a call)."""
    while True:
        msg = ws.receive_json()
        if msg.get("type") not in ("minutes", "minutes_low"):
            return msg


def set_user(user_id, **fields):
    with SessionLocal() as db:
        db.query(models.User).filter(models.User.id == user_id).update(fields)
        db.commit()


# ── authorisation ───────────────────────────────────────────────
def test_phone_lookup_shows_only_public_fields():
    b = legacy_user(phone=rand_phone())
    a = legacy_user(phone=rand_phone())
    r = client.get(f"/users/phone/{b['user']['phone']}", headers=auth(a["access_token"]))
    assert r.status_code == 200
    assert set(r.json()) == {"id", "name", "preferred_language"}   # no email, no phone number


def test_blocked_caller_cannot_find_or_call_the_person_who_blocked_them():
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    assert client.post(f"/users/block/{a['user']['phone']}", headers=auth(b["access_token"])).status_code == 200
    r = client.get(f"/users/phone/{b['user']['phone']}", headers=auth(a["access_token"]))
    assert r.status_code == 404
    r = client.post("/call/initiate", json={"callee_phone": b["user"]["phone"], "caller_language": "hindi"},
                    headers=auth(a["access_token"]))
    assert r.status_code == 404
    # blocking twice is harmless (and the database now refuses a duplicate row)
    assert client.post(f"/users/block/{a['user']['phone']}", headers=auth(b["access_token"])).json() == \
        {"status": "already blocked"}


def test_caller_without_a_number_cannot_call():
    b = legacy_user(phone=rand_phone())
    anonymous = legacy_user()
    r = client.post("/call/initiate", json={"callee_phone": b["user"]["phone"], "caller_language": "hindi"},
                    headers=auth(anonymous["access_token"]))
    assert r.status_code == 400 and "mobile number" in r.json()["detail"]


def test_call_record_uses_server_names_and_clamps_duration():
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    room = call(a, b)
    record = {"room_id": room, "caller_id": a["user"]["id"], "callee_id": b["user"]["id"],
              "caller_name": "FAKE NAME", "callee_name": "ALSO FAKE", "caller_language": "tamil",
              "callee_language": "tamil", "duration_seconds": 10 ** 9, "status": "hacked"}
    assert client.post("/call/record", json=record, headers=auth(a["access_token"])).json()["status"] == "saved"
    h = client.get("/call/history", headers=auth(b["access_token"])).json()["history"][0]
    assert h["other_name"] == "Test User" and h["other_language"] == "hindi"
    assert h["duration_seconds"] <= config.MAX_CALL_MINUTES * 60 + 120 and h["status"] == "completed"
    assert h["other_phone"] == a["user"]["phone"]


def test_old_calls_stop_ringing_and_cannot_be_answered():
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    room = call(a, b)
    pending = client.get("/call/pending", headers=auth(b["access_token"])).json()["calls"]
    assert [c["room_id"] for c in pending] == [room]
    with SessionLocal() as db:
        db.query(models.PendingCall).filter(models.PendingCall.room_id == room).update(
            {"created_at": datetime.now(timezone.utc) - timedelta(minutes=10)})
        db.commit()
        call_id = db.query(models.PendingCall).filter(models.PendingCall.room_id == room).one().id
    assert client.get("/call/pending", headers=auth(b["access_token"])).json()["calls"] == []
    assert client.post(f"/call/answer/{call_id}", headers=auth(b["access_token"])).status_code == 410


def test_finished_call_room_cannot_be_reopened_later():
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    room = call(a, b)
    with SessionLocal() as db:
        db.query(models.PendingCall).filter(models.PendingCall.room_id == room).update(
            {"created_at": datetime.now(timezone.utc) - timedelta(minutes=config.MAX_CALL_MINUTES + 30)})
        db.commit()
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect(f"/ws/{room}", headers=auth(a["access_token"])) as ws:
            ws.receive_text()
    assert e.value.code == 4003


def test_legacy_password_endpoints_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(main, "ALLOW_LEGACY_PASSWORD_AUTH", False)
    r = client.post("/auth/login", json={"email": "x@example.com", "password": "Whatever1"})
    assert r.status_code == 410


# ── suspension ──────────────────────────────────────────────────
def test_suspended_account_is_refused_everywhere():
    a = legacy_user(phone=rand_phone())
    set_user(a["user"]["id"], disabled_at=datetime.now(timezone.utc))
    r = client.get("/users/me", headers=auth(a["access_token"]))
    assert r.status_code == 403 and "suspended" in r.json()["detail"]
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect("/notify", headers=auth(a["access_token"])) as ws:
            ws.receive_text()
    assert e.value.code == 4001


# ── account deletion ────────────────────────────────────────────
def test_delete_account_removes_the_user_and_anonymises_shared_history():
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    room = call(a, b)
    record = {"room_id": room, "caller_id": a["user"]["id"], "callee_id": b["user"]["id"],
              "caller_name": "A", "callee_name": "B", "caller_language": "hindi",
              "callee_language": "hindi", "duration_seconds": 30}
    client.post("/call/record", json=record, headers=auth(a["access_token"]))
    client.post(f"/users/block/{b['user']['phone']}", headers=auth(a["access_token"]))

    r = client.delete("/users/me", headers=auth(a["access_token"]))
    assert r.status_code == 204
    assert client.get("/users/me", headers=auth(a["access_token"])).status_code == 401
    with SessionLocal() as db:
        assert db.query(models.User).filter(models.User.id == a["user"]["id"]).first() is None
        assert db.query(models.BlockedUser).filter(models.BlockedUser.blocker_id == a["user"]["id"]).count() == 0
        assert db.query(models.PendingCall).filter(models.PendingCall.room_id == room).count() == 0
    # B keeps the call in their history, without A's name or number
    h = client.get("/call/history", headers=auth(b["access_token"])).json()["history"]
    assert len(h) == 1 and h[0]["other_name"] == "Deleted user" and h[0]["other_phone"] is None


# ── rate limits ─────────────────────────────────────────────────
def test_phone_lookups_are_rate_limited():
    a = legacy_user(phone=rand_phone())
    codes = [client.get(f"/users/phone/{rand_phone()}", headers=auth(a["access_token"])).status_code
             for _ in range(21)]
    assert codes[:20] == [404] * 20 and codes[20] == 429
    r = client.get(f"/users/phone/{rand_phone()}", headers=auth(a["access_token"]))
    assert 1 <= int(r.headers["Retry-After"]) <= 60
    # one user's limit doesn't touch anyone else
    other = legacy_user(phone=rand_phone())
    assert client.get(f"/users/phone/{rand_phone()}", headers=auth(other["access_token"])).status_code == 404


def test_memory_limiter_window_resets():
    lim = ratelimit.RateLimiter()
    assert [lim.hit("k", 2, 1)[0] for _ in range(3)] == [True, True, False]
    time.sleep(1.1)
    assert lim.hit("k", 2, 1)[0] is True


def test_limiter_falls_back_to_memory_when_redis_is_down(caplog):
    lim = ratelimit.RateLimiter("redis://127.0.0.1:1/0")   # nothing listens on port 1
    assert lim.ping() is False
    assert [lim.hit("down", 2, 60)[0] for _ in range(3)] == [True, True, False]


@pytest.mark.skipif(not os.getenv("REDIS_TEST_URL"), reason="set REDIS_TEST_URL to test against a real Redis")
def test_redis_limiter_is_shared_between_instances():
    url = os.environ["REDIS_TEST_URL"]
    key = uniq("shared")
    one, two = ratelimit.RateLimiter(url), ratelimit.RateLimiter(url)   # like two server instances
    assert one.ping() is True and one.backend == "redis"
    assert one.hit(key, 3, 60)[0] and two.hit(key, 3, 60)[0] and one.hit(key, 3, 60)[0]
    assert two.hit(key, 3, 60)[0] is False


# ── WebSockets ──────────────────────────────────────────────────
def test_websocket_accepts_token_in_header():
    a = legacy_user(phone=rand_phone())
    with client.websocket_connect("/notify", headers=auth(a["access_token"])) as ws:
        ws.send_text("ping")
        assert ws.receive_text() == "pong"
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect("/notify", headers=auth("not-a-token")) as ws:
            ws.receive_text()
    assert e.value.code == 4001


def test_reconnected_notify_socket_survives_the_old_one_closing():
    """The phone's network flips (Wi-Fi → mobile data): it reconnects while the old connection
    lingers. When the old one finally closes, the new one must stay registered for incoming calls
    (this used to unregister it, and calls went unannounced until the next reconnect)."""
    a = legacy_user(phone=rand_phone())
    uid = a["user"]["id"]
    old = client.websocket_connect("/notify", headers=auth(a["access_token"])).__enter__()
    old.send_text("ping")
    old.receive_text()
    with client.websocket_connect("/notify", headers=auth(a["access_token"])) as new:
        new.send_text("ping")
        new.receive_text()
        registered = main.notify_sockets.get(uid)
        old.__exit__(None, None, None)   # the stale connection goes away only now
        time.sleep(0.2)
        assert registered is not None and main.notify_sockets.get(uid) is registered
        new.send_text("ping")
        assert new.receive_text() == "pong"


def test_calls_end_at_the_time_limit(monkeypatch):
    monkeypatch.setattr(config, "MAX_CALL_MINUTES", 0.02)   # 1.2 seconds
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    room = call(a, b)
    with client.websocket_connect(f"/ws/{room}", headers=auth(a["access_token"])) as wa:
        wa.send_text('{"language": "hindi"}')
        wa.receive_json()
        with client.websocket_connect(f"/ws/{room}", headers=auth(b["access_token"])) as wb:
            wb.send_text('{"language": "tamil"}')
            wb.receive_json()
            assert wa.receive_json()["type"] == "peer_joined"
            assert wb.receive_json()["type"] == "call_ended"
            ended = next_event(wa)
            assert ended["type"] == "call_ended" and ended["reason"] == "time_limit"


# ── logging ─────────────────────────────────────────────────────
def test_tokens_never_reach_the_logs():
    record = logging.LogRecord("uvicorn.error", logging.INFO, __file__, 1,
                               '%s - "WebSocket %s" [accepted]',
                               ("1.2.3.4:5", "/notify?token=eyJhbGciOiJIUzI1NiJ9.secret.sig"), None)
    logging_setup.RedactSecretsFilter().filter(record)
    assert "eyJ" not in record.getMessage() and "token=[redacted]" in record.getMessage()


# ── responses ───────────────────────────────────────────────────
def test_security_headers_and_readiness():
    r = client.get("/ready")
    assert r.status_code == 200 and r.json()["database"] is True
    for header in ("X-Content-Type-Options", "X-Frame-Options", "Cache-Control"):
        assert header in r.headers
    assert client.get("/health").json() == {"status": "ok"}


def test_oversized_request_is_refused():
    r = client.post("/auth/firebase", content=b"x" * (70 * 1024), headers={"Content-Type": "application/json"})
    assert r.status_code == 413


# ── production settings ─────────────────────────────────────────
def _boot(env: dict) -> subprocess.CompletedProcess:
    clean = {k: v for k, v in os.environ.items()
             if k not in ("SECRET_KEY", "DATABASE_URL", "FIREBASE_PROJECT_ID", "FIREBASE_AUTH_EMULATOR_HOST",
                          "APP_ENV", "RENDER", "REQUIRE_CONSENT")}
    return subprocess.run([sys.executable, "-c", "import config; print('started')"], cwd=BACKEND,
                          env={**clean, **env}, capture_output=True, text=True, timeout=60)


def test_production_refuses_unsafe_settings():
    r = _boot({"RENDER": "true", "DATABASE_URL": "sqlite:///x.db"})
    assert r.returncode != 0
    for problem in ("SECRET_KEY", "PostgreSQL", "FIREBASE_PROJECT_ID"):
        assert problem in r.stderr


def test_production_refuses_the_sign_in_emulator():
    r = _boot({"APP_ENV": "production", "SECRET_KEY": "x" * 40, "DATABASE_URL": "postgresql://u@h/db",
               "FIREBASE_PROJECT_ID": "langcall-prod", "FIREBASE_AUTH_EMULATOR_HOST": "localhost:9099"})
    assert r.returncode != 0 and "forge" in r.stderr


def test_production_starts_with_good_settings():
    r = _boot({"APP_ENV": "production", "SECRET_KEY": "x" * 40, "DATABASE_URL": "postgres://u@h/db",
               "FIREBASE_PROJECT_ID": "langcall-prod"})
    assert r.returncode == 0 and "started" in r.stdout, r.stderr


# ── ringing ends for both sides ───────────────────────────────────
def _pending_id(room):
    with SessionLocal() as db:
        return db.query(models.PendingCall).filter(models.PendingCall.room_id == room).one().id


def test_declined_call_tells_the_caller_at_once():
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    room = call(a, b)
    call_id = _pending_id(room)
    with client.websocket_connect(f"/ws/{room}", headers=auth(a["access_token"])) as wa:
        wa.send_text('{"language": "hindi"}')
        assert wa.receive_json()["type"] == "joined"
        assert client.post(f"/call/decline/{call_id}", headers=auth(b["access_token"])).status_code == 204
        msg = wa.receive_json()
        assert msg["type"] == "call_declined" and b["user"]["name"] in msg["msg"]
    # it can't be answered afterwards, and isn't offered as ringing
    assert client.post(f"/call/answer/{call_id}", headers=auth(b["access_token"])).status_code == 410
    assert client.get("/call/pending", headers=auth(b["access_token"])).json()["calls"] == []


def test_only_the_callee_can_decline():
    a, b, c = (legacy_user(phone=rand_phone()) for _ in range(3))
    room = call(a, b)
    call_id = _pending_id(room)
    assert client.post(f"/call/decline/{call_id}", headers=auth(c["access_token"])).status_code == 404
    assert client.post(f"/call/decline/{call_id}", headers=auth(a["access_token"])).status_code == 404


def test_callee_stops_ringing_when_the_caller_hangs_up():
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    with client.websocket_connect("/notify", headers=auth(b["access_token"])) as nb:
        room = call(a, b)
        assert nb.receive_json()["type"] == "incoming_call"
        with client.websocket_connect(f"/ws/{room}", headers=auth(a["access_token"])) as wa:
            wa.send_text('{"language": "hindi"}')
            wa.receive_json()
        msg = nb.receive_json()             # the caller closed normally (pressed End)
        assert msg == {"type": "call_cancelled", "call_id": _pending_id(room), "room_id": room,
                       "reason": "caller_hung_up"}
    assert client.post(f"/call/answer/{_pending_id(room)}", headers=auth(b["access_token"])).status_code == 410


def test_no_answer_stops_the_callee_ringing_too(monkeypatch):
    monkeypatch.setattr(config, "RING_TIMEOUT_SECONDS", 0.3)
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    with client.websocket_connect("/notify", headers=auth(b["access_token"])) as nb:
        room = call(a, b)
        nb.receive_json()
        with client.websocket_connect(f"/ws/{room}", headers=auth(a["access_token"])) as wa:
            wa.send_text('{"language": "hindi"}')
            wa.receive_json()
            assert wa.receive_json()["type"] == "call_timeout"
            assert nb.receive_json()["reason"] == "no_answer"


def test_answered_call_is_not_cancelled_when_the_caller_hangs_up_later():
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    room = call(a, b)
    with client.websocket_connect(f"/ws/{room}", headers=auth(a["access_token"])) as wa:
        wa.send_text('{"language": "hindi"}')
        wa.receive_json()
        assert client.post(f"/call/answer/{_pending_id(room)}", headers=auth(b["access_token"])).status_code == 200
        with client.websocket_connect(f"/ws/{room}", headers=auth(b["access_token"])) as wb:
            wb.send_text('{"language": "tamil"}')
            wb.receive_json()
            assert next_event(wa)["type"] == "peer_joined"
        assert next_event(wa)["type"] == "peer_left"
    with SessionLocal() as db:
        assert db.query(models.PendingCall).filter(models.PendingCall.room_id == room).one().ended_at is None
