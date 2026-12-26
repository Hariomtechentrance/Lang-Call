"""Attacks from the security review (26 Dec 2026): each test tries one and checks it fails.

  - every endpoint needs a sign-in, except a short list of public ones (no endpoint left open by mistake)
  - per-IP limits can't be dodged with a made-up X-Forwarded-For, or by changing IPv6 address
  - a request body sent in chunks (no Content-Length) can't be bigger than the limit
  - audio sent faster than real time doesn't reach the (paid) speech services
  - sign-in methods the app doesn't offer (anonymous …) are refused
  - looking people up by number needs a number of your own, as calling does
"""
import time
import uuid
from types import SimpleNamespace

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import config
import firebase_service
import main
import ratelimit

client = TestClient(main.app)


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


# ── no endpoint is open by mistake ──────────────────────────────
# Everything else must refuse a request without a sign-in. Adding a public endpoint means adding
# it here, on purpose.
PUBLIC = {
    ("GET", "/"), ("GET", "/privacy"), ("GET", "/terms"), ("GET", "/refunds"), ("GET", "/child-safety"),
    ("GET", "/grievance"), ("POST", "/grievance"), ("GET", "/grievance/status"), ("POST", "/grievance/status"),
    ("GET", "/notice"), ("GET", "/delete-account"), ("GET", "/robots.txt"),
    ("GET", "/legal"), ("GET", "/legal/notice"), ("POST", "/grievances"), ("GET", "/grievances/{ticket}"),
    ("GET", "/languages"), ("GET", "/health"), ("GET", "/ready"),
    # signing in (the legacy ones answer 410 in production)
    ("POST", "/auth/register"), ("POST", "/auth/login"), ("POST", "/auth/firebase"),
    # the admin panel's page and its sign-in (every other /admin/api call needs the admin session)
    ("GET", "/admin"), ("GET", "/admin/"), ("GET", "/admin/api/config"),
    ("POST", "/admin/api/session"), ("DELETE", "/admin/api/session"),
    # the API explorer: development only (config.ENABLE_DOCS is off in production)
    ("GET", "/docs"), ("GET", "/docs/oauth2-redirect"), ("GET", "/openapi.json"),
}


def _routes():
    for route in main.app.routes:
        if isinstance(route, APIRoute) or (hasattr(route, "methods") and hasattr(route, "path")):
            for method in sorted(route.methods or ()):
                if method != "HEAD":
                    yield method, route.path


def _fill(path: str) -> str:
    return path.replace("{phone}", "+919876500000").replace("{ticket}", "LC-AAAAAAAA").replace(
        "{room_id}", "call_x").replace("{user_id}", "1").replace("{report_id}", "1").replace(
        "{grievance_id}", "1").replace("{call_id}", "1")


def test_every_endpoint_needs_a_sign_in_unless_it_is_meant_to_be_public(monkeypatch):
    monkeypatch.setattr(config, "ADMIN_EMAILS", frozenset({"boss@example.com"}))
    checked = []
    for method, path in _routes():
        if (method, path) in PUBLIC:
            continue
        url = _fill(path)
        assert "{" not in url, f"add a value for {path} to _fill()"
        kwargs = {"json": {}} if method in ("POST", "PUT", "DELETE") else {}
        # with no sign-in, with a junk token, and (for the admin panel) with the panel's header but no session
        for headers in ({}, auth("junk"), {"X-LangCall-Admin": "1"}):
            r = client.request(method, url, headers=headers, **kwargs)
            assert r.status_code in (401, 403), f"{method} {path} answered {r.status_code} without a sign-in"
        checked.append((method, path))
    assert len(checked) > 30   # the app's and the admin panel's endpoints


# ── client IP for per-IP limits ─────────────────────────────────
def _req(headers=None, host="10.0.0.1"):
    return SimpleNamespace(headers=headers or {}, client=SimpleNamespace(host=host))


def test_client_ip_comes_from_the_edge_header_not_forwarded_for(monkeypatch):
    monkeypatch.setattr(config, "CLIENT_IP_HEADERS", ["cf-connecting-ip", "true-client-ip"])
    assert ratelimit.client_ip(_req({"cf-connecting-ip": "203.0.113.7", "x-forwarded-for": "1.2.3.4"})) == "203.0.113.7"
    assert ratelimit.client_ip(_req({"true-client-ip": "198.51.100.2"})) == "198.51.100.2"
    # junk in the header: fall back to the connection's address, never use the junk as a key
    assert ratelimit.client_ip(_req({"cf-connecting-ip": "not-an-ip"}, host="10.0.0.9")) == "10.0.0.9"
    # one IPv6 connection holds a whole /64: it counts as one address
    a = ratelimit.client_ip(_req({"cf-connecting-ip": "2001:db8:1:2::1"}))
    b = ratelimit.client_ip(_req({"cf-connecting-ip": "2001:db8:1:2:ffff:ffff:ffff:fffe"}))
    assert a == b == "2001:db8:1:2::/64"
    assert ratelimit.client_ip(_req({"cf-connecting-ip": "::ffff:203.0.113.9"})) == "203.0.113.9"


def test_a_made_up_forwarded_for_does_not_dodge_the_complaint_limit(monkeypatch):
    monkeypatch.setattr(config, "CLIENT_IP_HEADERS", ["cf-connecting-ip"])
    body = {"name": "Spammer", "email": "spam@example.com", "category": "other",
            "description": "Filling the Grievance Officer's inbox."}
    codes = [client.post("/grievances", json=body, headers={"CF-Connecting-IP": "203.0.113.50",
                                                             "X-Forwarded-For": f"10.9.8.{i}"}).status_code
             for i in range(6)]
    assert codes == [201] * 5 + [429]
    # someone else (another real address) is not affected
    r = client.post("/grievances", json=body, headers={"CF-Connecting-IP": "203.0.113.51"})
    assert r.status_code == 201


# ── request size ────────────────────────────────────────────────
def test_a_chunked_body_over_the_limit_is_refused():
    def chunks():
        for _ in range(10):
            yield b"x" * 10_000          # 100 KB, sent without a Content-Length
    r = client.post("/grievances", content=chunks(), headers={"Content-Type": "application/json"})
    assert r.status_code == 413
    r = client.post("/grievance", content=chunks(), headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert r.status_code == 413
    # a normal one still works
    r = client.post("/grievances", json={"name": "Asha", "phone": "9876500011", "category": "other",
                                         "description": "A normal complaint, well under the limit."})
    assert r.status_code == 201


def test_a_declared_body_over_the_limit_is_refused():
    r = client.post("/grievances", content=b"x" * (main.MAX_BODY_BYTES + 1), headers={"Content-Type": "application/json"})
    assert r.status_code == 413


# ── speech-service costs ────────────────────────────────────────
class _CountingSegmenter:
    """Stands in for the voice detector: records the audio that got past the rate limit."""
    pieces = []

    def __init__(self):
        self.in_speech = False

    def feed(self, data):
        _CountingSegmenter.pieces.append(len(data))
        return []


def test_audio_sent_faster_than_real_time_is_dropped(monkeypatch):
    monkeypatch.setattr(main, "UtteranceSegmenter", _CountingSegmenter)
    _CountingSegmenter.pieces = []
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    r = client.post("/call/initiate", json={"callee_phone": b["user"]["phone"], "caller_language": "hindi"},
                    headers=auth(a["access_token"]))
    room = r.json()["room_id"]
    second = main.AUDIO_BYTES_PER_SECOND
    with client.websocket_connect(f"/ws/{room}", headers=auth(a["access_token"])) as wa:
        wa.send_text('{"language": "hindi"}')
        wa.receive_json()
        with client.websocket_connect(f"/ws/{room}", headers=auth(b["access_token"])) as wb:
            wb.send_text('{"language": "tamil"}')
            wb.receive_json()
            assert wa.receive_json()["type"] == "peer_joined"
            started = time.monotonic()
            for _ in range(60):                  # a minute of audio, sent at once
                wb.send_bytes(b"\x01\x00" * (second // 2))
            elapsed = time.monotonic() - started
            time.sleep(0.2)
            wb.send_bytes(b"\x00" * 100)         # a marker: once it arrives, everything before it has
            deadline = time.monotonic() + 5
            while 100 not in _CountingSegmenter.pieces and time.monotonic() < deadline:
                time.sleep(0.02)
    assert 100 in _CountingSegmenter.pieces
    passed = sum(p for p in _CountingSegmenter.pieces if p != 100)
    allowed = main.AUDIO_BURST_BYTES + (elapsed + 0.5) * second * main.AUDIO_RATE_ALLOWANCE
    assert passed <= allowed, f"{passed / second:.1f} s of audio got through in {elapsed:.1f} s"
    assert passed >= 7 * second      # a few seconds held back by bad network still get through


# ── sign-in ─────────────────────────────────────────────────────
def test_sign_in_methods_the_app_does_not_offer_are_refused(monkeypatch):
    for provider in ("anonymous", "custom", "github.com"):
        monkeypatch.setattr(firebase_service, "verify_id_token", lambda token, p=provider: firebase_service.FirebaseIdentity(
            uid=uniq("fb"), provider=p, email=None, email_verified=False, phone=None, name=None))
        r = client.post("/auth/firebase", json={"id_token": "anything"})
        assert r.status_code == 403 and "isn't supported" in r.json()["detail"], provider


def test_looking_up_numbers_needs_a_number_of_your_own():
    b = legacy_user(phone=rand_phone())
    no_number = legacy_user()
    r = client.get(f"/users/phone/{b['user']['phone']}", headers=auth(no_number["access_token"]))
    assert r.status_code == 400 and "mobile number" in r.json()["detail"]
