"""Admin panel (admin.py) and reporting a user (POST /reports)."""
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from jose import jwt

import auth as auth_module
import config
import firebase_emulator as fe
import main
import models
from database import SessionLocal

pytestmark = pytest.mark.skipif(not fe.available(), reason="Firebase Auth emulator not running")

ADMIN = "owner@langcall.example"
H = {"X-LangCall-Admin": "1"}
client = TestClient(main.app)


def uniq(prefix="u"):
    return f"{prefix}{uuid.uuid4().hex[:8]}"


def rand_phone():
    return "+9198" + str(uuid.uuid4().int)[:8]


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def legacy_user(phone=None, name="Test User"):
    r = client.post("/auth/register", json={"name": name, "email": f"{uniq()}@example.com", "phone": phone,
                                            "password": "Legacy123", "preferred_language": "hindi"})
    assert r.status_code == 201, r.text
    return r.json()


def call(a, b):
    r = client.post("/call/initiate", json={"callee_phone": b["user"]["phone"], "caller_language": "hindi"},
                    headers=bearer(a["access_token"]))
    assert r.status_code == 200, r.text
    return r.json()["room_id"]


@pytest.fixture()
def admin(monkeypatch):
    """A signed-in admin: a TestClient whose cookie jar holds the admin session."""
    monkeypatch.setattr(config, "ADMIN_EMAILS", frozenset({ADMIN}))
    c = TestClient(main.app)
    token = fe.sign_in_google(uniq("admin"), ADMIN, "Owner")["idToken"]
    r = c.post("/admin/api/session", json={"id_token": token}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["email"] == ADMIN
    return c


def get(c, path, **kw):
    r = c.get(f"/admin/api{path}", headers=H, **kw)
    assert r.status_code == 200, r.text
    return r.json()


def post(c, path, body, expect=200):
    r = c.post(f"/admin/api{path}", json=body, headers=H)
    assert r.status_code == expect, r.text
    return r.json()


# ── turning it on, signing in ───────────────────────────────────
def test_admin_panel_is_off_until_admins_are_set(monkeypatch):
    monkeypatch.setattr(config, "ADMIN_EMAILS", frozenset())
    assert client.get("/admin/api/me", headers=H).status_code == 404
    assert client.get("/admin/api/config").json()["enabled"] is False
    page = client.get("/admin")
    assert page.status_code == 200 and "LangCall Admin" in page.text
    csp = page.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in csp and "script-src 'self' https://www.gstatic.com" in csp
    assert client.get("/admin/assets/admin.js").status_code == 200


def test_only_listed_verified_emails_can_sign_in(monkeypatch):
    unverified = f"{uniq('staff')}@langcall.example"
    monkeypatch.setattr(config, "ADMIN_EMAILS", frozenset({ADMIN, unverified}))
    other = fe.sign_in_google(uniq("g"), f"{uniq()}@gmail.com")["idToken"]
    r = client.post("/admin/api/session", json={"id_token": other}, headers=H)
    assert r.status_code == 403
    # An admin's address, but signed up with email + password and never verified: refused
    signup = fe.sign_up_email(unverified, "Password123")
    assert client.post("/admin/api/session", json={"id_token": signup["idToken"]}, headers=H).status_code == 403
    fe.verify_email(signup["idToken"], unverified)
    verified = fe.sign_in_email(unverified, "Password123")["idToken"]
    assert client.post("/admin/api/session", json={"id_token": verified}, headers=H).status_code == 200
    assert client.post("/admin/api/session", json={"id_token": "garbage-token-xyz"}, headers=H).status_code == 401


def test_admin_requests_need_the_header_and_a_session(admin):
    assert admin.get("/admin/api/me").status_code == 403            # no X-LangCall-Admin header
    assert admin.get("/admin/api/me", headers=H).json()["email"] == ADMIN
    assert client.get("/admin/api/me", headers=H).status_code == 401  # a browser without the cookie
    signin = fe.sign_in_google(uniq("admin"), ADMIN)["idToken"]
    assert client.post("/admin/api/session", json={"id_token": signin}).status_code == 403   # no header


def test_removing_an_admin_ends_their_access(admin, monkeypatch):
    assert admin.get("/admin/api/me", headers=H).status_code == 200
    monkeypatch.setattr(config, "ADMIN_EMAILS", frozenset({"someone.else@langcall.example"}))
    assert admin.get("/admin/api/me", headers=H).status_code == 401


def test_an_app_session_is_not_an_admin_session(monkeypatch):
    monkeypatch.setattr(config, "ADMIN_EMAILS", frozenset({ADMIN}))
    a = legacy_user(phone=rand_phone())
    c = TestClient(main.app)
    c.cookies.set("langcall_admin", a["access_token"], path="/admin")
    assert c.get("/admin/api/me", headers=H).status_code == 401
    # …and a forged admin session signed with the app's key doesn't pass either
    forged = jwt.encode({"typ": "admin", "email": ADMIN, "exp": int(time.time()) + 600},
                        auth_module.SECRET_KEY, algorithm="HS256")
    c.cookies.set("langcall_admin", forged, path="/admin")
    assert c.get("/admin/api/me", headers=H).status_code == 401
    # Nor does an admin session work as an app session
    admin_client = TestClient(main.app)
    token = fe.sign_in_google(uniq("admin"), ADMIN)["idToken"]
    admin_client.post("/admin/api/session", json={"id_token": token}, headers=H)
    cookie = admin_client.cookies.get("langcall_admin")
    assert client.get("/users/me", headers=bearer(cookie)).status_code == 401


def test_sign_out_clears_the_cookie(admin):
    assert admin.delete("/admin/api/session", headers=H).status_code == 200
    assert admin.get("/admin/api/me", headers=H).status_code == 401


# ── reports from the app ────────────────────────────────────────
def test_reporting_someone_you_called(admin):
    a, b = legacy_user(phone=rand_phone(), name="Asha"), legacy_user(phone=rand_phone(), name="Bad Caller")
    room = call(b, a)                          # b called a
    r = client.post("/reports", json={"room_id": room, "reason": "abuse", "details": "Shouted threats", "block": True},
                    headers=bearer(a["access_token"]))
    assert r.status_code == 201, r.text
    assert r.json()["blocked"] is True
    # Blocked: b can no longer reach a
    again = client.post("/call/initiate", json={"callee_phone": a["user"]["phone"], "caller_language": "hindi"},
                        headers=bearer(b["access_token"]))
    assert again.status_code == 404
    # Reporting the same person again keeps one open report, with both details
    r2 = client.post("/reports", json={"room_id": room, "reason": "abuse", "details": "Called back to insult"},
                     headers=bearer(a["access_token"]))
    assert r2.status_code == 201
    with SessionLocal() as db:
        rows = db.query(models.Report).filter(models.Report.reported_id == b["user"]["id"]).all()
        assert len(rows) == 1 and "Shouted threats" in rows[0].details and "insult" in rows[0].details

    listed = get(admin, "/reports?status=open")
    mine = [x for x in listed["reports"] if x["reported"]["id"] == b["user"]["id"]]
    assert mine and mine[0]["reporter"]["name"] == "Asha" and mine[0]["reason"] == "abuse"
    assert listed["counts"]["open"] >= 1


def test_only_people_on_the_call_can_report():
    a, b, c = (legacy_user(phone=rand_phone()) for _ in range(3))
    room = call(a, b)
    r = client.post("/reports", json={"room_id": room, "reason": "spam"}, headers=bearer(c["access_token"]))
    assert r.status_code == 403
    bad_reason = client.post("/reports", json={"room_id": room, "reason": "boring"}, headers=bearer(b["access_token"]))
    assert bad_reason.status_code == 400
    unknown = client.post("/reports", json={"room_id": "call_nope", "reason": "spam"}, headers=bearer(b["access_token"]))
    assert unknown.status_code == 403


def test_suspending_from_a_report_closes_all_reports_about_that_person(admin):
    bad = legacy_user(phone=rand_phone(), name="Spammer")
    victims = [legacy_user(phone=rand_phone()) for _ in range(2)]
    for v in victims:
        room = call(bad, v)
        assert client.post("/reports", json={"room_id": room, "reason": "spam"},
                           headers=bearer(v["access_token"])).status_code == 201
    reports = [x for x in get(admin, "/reports")["reports"] if x["reported"]["id"] == bad["user"]["id"]]
    assert len(reports) == 2 and reports[0]["reported"]["open_reports"] == 2
    out = post(admin, f"/reports/{reports[0]['id']}", {"status": "resolved", "suspend": True, "note": "Two spam reports"})
    assert out["closed"] == 2 and out["suspended"] is True
    # Suspended: every request is refused, and closed reports can't be decided again
    assert client.get("/users/me", headers=bearer(bad["access_token"])).status_code == 401   # session ended
    post(admin, f"/reports/{reports[1]['id']}", {"status": "dismissed"}, expect=409)
    detail = get(admin, f"/users/{bad['user']['id']}")
    assert detail["user"]["suspended"] and "Report #" in detail["user"]["suspended_reason"]
    assert any(a["action"] == "report_resolved" for a in detail["admin_actions"])


def test_dismissing_a_report(admin):
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    room = call(a, b)
    client.post("/reports", json={"room_id": room, "reason": "other", "details": "Misunderstanding"},
                headers=bearer(b["access_token"]))
    rid = next(x["id"] for x in get(admin, "/reports")["reports"] if x["reported"]["id"] == a["user"]["id"])
    post(admin, f"/reports/{rid}", {"status": "dismissed", "suspend": True}, expect=400)   # can't suspend on dismiss
    post(admin, f"/reports/{rid}", {"status": "dismissed", "note": "Language mix-up"})
    assert client.get("/users/me", headers=bearer(a["access_token"])).status_code == 200   # not suspended
    dismissed = get(admin, "/reports?status=dismissed")["reports"]
    assert any(x["id"] == rid and x["admin_note"] == "Language mix-up" for x in dismissed)


# ── managing accounts ───────────────────────────────────────────
def test_suspend_and_restore(admin):
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    post(admin, f"/users/{a['user']['id']}/suspend", {"reason": "Abusive calls"})
    assert client.get("/users/me", headers=bearer(a["access_token"])).status_code == 401
    # Nobody can call a suspended account, and it can't sign in again
    r = client.post("/call/initiate", json={"callee_phone": a["user"]["phone"], "caller_language": "hindi"},
                    headers=bearer(b["access_token"]))
    assert r.status_code == 404
    login = client.post("/auth/login", json={"email": a["user"]["email"], "password": "Legacy123"})
    assert login.status_code == 403
    post(admin, f"/users/{a['user']['id']}/unsuspend", {"reason": "Appeal accepted"})
    assert client.post("/auth/login", json={"email": a["user"]["email"], "password": "Legacy123"}).status_code == 200
    actions = [x["action"] for x in get(admin, "/audit")["actions"][:5]]
    assert "unsuspend" in actions and "suspend" in actions
    assert len(post(admin, "/users/1/suspend", {"reason": "x"}, expect=422)) > 0   # reasons need 3+ characters


def test_suspended_number_cannot_come_back_on_a_new_account(admin):
    phone = rand_phone()
    signin = fe.sign_in_phone(phone)
    first = client.post("/auth/firebase", json={"id_token": signin["idToken"],
                                                "name": "Abuser", "preferred_language": "hindi"}).json()
    post(admin, f"/users/{first['user']['id']}/suspend", {"reason": "Threats"})
    # They delete that Firebase sign-in and verify the same number on a brand-new one: still refused
    fe._post("accounts:delete", {"idToken": signin["idToken"]})
    again = fe.sign_in_phone(phone)
    assert again["localId"] != signin["localId"]
    r = client.post("/auth/firebase", json={"id_token": again["idToken"]})
    assert r.status_code == 403 and "suspended" in r.json()["detail"]


def test_give_and_take_minutes(admin):
    a = legacy_user(phone=rand_phone())
    uid = a["user"]["id"]
    client.get("/wallet", headers=bearer(a["access_token"]))       # free minutes arrive
    start = get(admin, f"/users/{uid}")["user"]["balance_seconds"]
    out = post(admin, f"/users/{uid}/minutes", {"minutes": 15, "reason": "Goodwill: dropped call"})
    assert out["balance_seconds"] == start + 900
    history = client.get("/wallet", headers=bearer(a["access_token"])).json()["history"]
    assert history[0]["label"] == "15 minutes from LangCall" and history[0]["kind"] == "adjustment"
    out = post(admin, f"/users/{uid}/minutes", {"minutes": -100000, "reason": "Refunded purchase"})
    assert out["balance_seconds"] == 0                               # never below zero
    post(admin, f"/users/{uid}/minutes", {"minutes": -5, "reason": "Nothing left"}, expect=400)


def test_admin_delete_account(admin):
    a, b = legacy_user(phone=rand_phone(), name="Gone Soon"), legacy_user(phone=rand_phone(), name="Reporter")
    room = call(a, b)
    client.post("/reports", json={"room_id": room, "reason": "scam"}, headers=bearer(b["access_token"]))
    client.post("/reports", json={"room_id": room, "reason": "other"}, headers=bearer(a["access_token"]))
    post(admin, f"/users/{a['user']['id']}/delete", {"reason": "Fraud confirmed"})
    assert admin.get(f"/admin/api/users/{a['user']['id']}", headers=H).status_code == 404
    with SessionLocal() as db:
        about = db.query(models.Report).filter(models.Report.reported_id == a["user"]["id"]).one()
        assert about.status == "resolved" and about.action == "deleted"
        filed = db.query(models.Report).filter(models.Report.reported_id == b["user"]["id"]).one()
        assert filed.reporter_id == 0                                 # what they filed no longer says who
    entry = next(x for x in get(admin, "/audit")["actions"] if x["action"] == "delete")
    assert entry["details"].startswith("Gone Soon") and entry["target"]["deleted"]


# ── monitoring ──────────────────────────────────────────────────
def test_overview_users_and_server_pages(admin):
    phone = rand_phone()
    a = legacy_user(phone=phone, name="Priya Searchable")
    client.get("/users/me", headers={**bearer(a["access_token"]), "X-LangCall-App": "1.4 (5); Android 13; vivo V2146"})
    over = get(admin, "/overview")
    assert over["users"]["total"] >= 1 and len(over["series"]) == 14
    assert over["health"]["env"] == "development"
    found = get(admin, "/users?q=priya searchable")["users"]
    assert [u["id"] for u in found] == [a["user"]["id"]]
    assert found[0]["app_info"] == "1.4 (5); Android 13; vivo V2146" and found[0]["last_seen_at"]
    by_number = get(admin, f"/users?q={phone[-10:-5]} {phone[-5:]}")["users"]   # typed with a space
    assert any(u["id"] == a["user"]["id"] for u in by_number)
    assert get(admin, f"/users?q=%23{a['user']['id']}")["users"][0]["id"] == a["user"]["id"]
    assert admin.get("/admin/api/users?status=bogus", headers=H).status_code == 422
    server = get(admin, "/server")
    assert ADMIN in server["settings"]["admins"] and "pipeline" in server
    assert get(admin, "/calls?status=not_answered")["total"] >= 0


def test_live_calls_and_ending_one(admin):
    a, b = legacy_user(phone=rand_phone(), name="Caller"), legacy_user(phone=rand_phone(), name="Callee")
    room = call(a, b)
    with client.websocket_connect(f"/ws/{room}", headers=bearer(a["access_token"])) as wa:
        wa.send_text('{"language": "hindi"}')
        wa.receive_json()
        with client.websocket_connect(f"/ws/{room}", headers=bearer(b["access_token"])) as wb:
            wb.send_text('{"language": "tamil"}')
            wb.receive_json()
            assert wa.receive_json()["type"] == "peer_joined"
            live = get(admin, "/calls/live")["calls"]
            mine = next(c for c in live if c["room_id"] == room)
            assert mine["state"] == "in_call" and mine["caller"]["name"] == "Caller" and mine["callee"]["language"] == "tamil"
            post(admin, f"/calls/live/{room}/end", {"reason": "Testing the panel"})
            ended = wb.receive_json()
            assert ended["type"] == "call_ended" and ended["reason"] == "ended_by_admin"
    post(admin, f"/calls/live/{room}/end", {"reason": "Again"}, expect=404)


def test_suspending_someone_ends_their_call(admin):
    a, b = legacy_user(phone=rand_phone()), legacy_user(phone=rand_phone())
    room = call(a, b)
    with client.websocket_connect(f"/ws/{room}", headers=bearer(a["access_token"])) as wa:
        wa.send_text('{"language": "hindi"}')
        wa.receive_json()
        with client.websocket_connect(f"/ws/{room}", headers=bearer(b["access_token"])) as wb:
            wb.send_text('{"language": "tamil"}')
            wb.receive_json()
            wa.receive_json()
            post(admin, f"/users/{a['user']['id']}/suspend", {"reason": "Abuse during a call"})
            msg = wb.receive_json()
            assert msg["type"] == "call_ended" and msg["msg"] == "The call has ended."
