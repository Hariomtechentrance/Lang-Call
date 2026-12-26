"""Launch in India: public pages, consent, complaints, data download, the 180-day record of deleted
accounts, push messages for incoming calls, and the admin panel's side of these."""
import re
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import accounts
import config
import firebase_emulator as fe
import legal
import main
import models
import push
import site_pages
from database import SessionLocal

client = TestClient(main.app)
H = {"X-LangCall-Admin": "1"}
ADMIN = "owner@langcall.example"


def uniq(prefix="u"):
    return f"{prefix}{uuid.uuid4().hex[:8]}"


def rand_phone():
    return "+9197" + str(uuid.uuid4().int)[:8]


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def legacy_user(name="Test User", phone=None):
    r = client.post("/auth/register", json={"name": name, "email": f"{uniq()}@example.com",
                                            "phone": phone or rand_phone(), "password": "Legacy123",
                                            "preferred_language": "kannada"})
    assert r.status_code == 201, r.text
    return r.json()


def accept(user):
    r = client.post("/users/me/consent", json={"version": legal.CONSENT_VERSION, "age_confirmed": True,
                                               "language": "kn"}, headers=bearer(user["access_token"]))
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture()
def consent_on(monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_CONSENT", True)


@pytest.fixture()
def business(monkeypatch):
    for name, value in {"COMPANY_NAME": "Example Translations Pvt Ltd", "COMPANY_ADDRESS": "1 MG Road, Bengaluru 560001",
                        "SUPPORT_EMAIL": "help@example.in", "GRIEVANCE_OFFICER_NAME": "Asha Rao",
                        "GRIEVANCE_EMAIL": "grievance@example.in", "PUBLIC_URL": "https://example.in"}.items():
        monkeypatch.setattr(config, name, value)


# ── public pages ────────────────────────────────────────────────
PAGES = ["/", "/privacy", "/terms", "/refunds", "/grievance", "/grievance/status", "/delete-account",
         "/child-safety", "/notice"]


def test_every_public_page_renders_with_a_strict_policy():
    for path in PAGES:
        r = client.get(path)
        assert r.status_code == 200, path
        assert "{{" not in r.text, f"unfilled placeholder on {path}"
        csp = r.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in csp and "style-src 'self'" in csp
        if path == "/delete-account":
            assert "https://www.gstatic.com" in csp and 'data-config=' in r.text
        else:
            assert "script-src 'none'" in csp and "<script" not in r.text
    assert client.get("/site-assets/site.css").status_code == 200
    assert client.get("/site-assets/delete.js").status_code == 200


def test_pages_show_what_is_missing_until_the_business_details_are_set(monkeypatch):
    monkeypatch.setattr(config, "COMPANY_NAME", "")
    monkeypatch.setattr(config, "GRIEVANCE_OFFICER_NAME", "")
    page = client.get("/privacy").text
    assert '<mark class="todo">[Company legal name — set COMPANY_NAME]</mark>' in page
    assert "set GRIEVANCE_OFFICER_NAME" in client.get("/grievance").text
    assert "COMPANY_NAME" in config.missing_business_details()


def test_pages_use_the_business_details(business):
    for path in ("/privacy", "/terms", "/grievance", "/"):
        text = client.get(path).text
        assert "Example Translations Pvt Ltd" in text and 'class="todo"' not in text, path
    assert "Asha Rao" in client.get("/grievance").text
    assert config.missing_business_details() == []


def test_privacy_policy_covers_what_the_law_and_play_ask_for():
    text = client.get("/privacy").text
    for must in ("never record your calls", "Data Protection Board", "180 days", "18 or older",
                 "Download my data", "/delete-account", "Google", "Nominate"):
        assert must in text, must
    terms = client.get("/terms").text
    for must in ("112", "Grievance Appellate Committee", "gac.gov.in", "36 hours", "Karnataka", "paedophilic"):
        assert must in terms, must


def test_notice_in_south_indian_languages():
    for lang, word in (("kn", "ಗೌಪ್ಯತಾ"), ("ta", "தனியுரிமை"), ("te", "గోప్యతా"), ("ml", "സ്വകാര്യതാ"), ("hi", "गोपनीयता")):
        page = client.get(f"/notice?lang={lang}")
        assert page.status_code == 200 and word in page.text and f'lang="{lang}"' in page.text
        data = client.get(f"/legal/notice?lang={lang}").json()
        assert data["language"] == lang and data["version"] == legal.CONSENT_VERSION and len(data["points"]) == 4
        assert "{company}" not in data["intro"] and "{grievance}" not in data["rights"]
    assert client.get("/legal/notice?lang=xx").json()["language"] == "en"
    info = client.get("/legal").json()
    assert info["links"]["delete_account"] == "/delete-account" and "content" in info["grievance_categories"]


def test_every_placeholder_in_the_pages_is_known():
    for f in site_pages.SITE_DIR.glob("*.html"):
        site_pages.fill(f.read_text(encoding="utf-8"))   # raises on an unknown {{placeholder}}


# ── consent ─────────────────────────────────────────────────────
def test_no_calls_before_accepting_the_terms(consent_on):
    a, b = legacy_user("Caller"), legacy_user("Callee")
    me = client.get("/users/me", headers=bearer(a["access_token"])).json()
    assert me["needs_consent"] is True
    r = client.post("/call/initiate", json={"callee_phone": b["user"]["phone"], "caller_language": "hindi"},
                    headers=bearer(a["access_token"]))
    assert r.status_code == 403 and "Terms of Use" in r.json()["detail"]

    bad = client.post("/users/me/consent", json={"version": legal.CONSENT_VERSION, "age_confirmed": False},
                      headers=bearer(a["access_token"]))
    assert bad.status_code == 400 and "18" in bad.json()["detail"]
    old = client.post("/users/me/consent", json={"version": "2020-01-01", "age_confirmed": True},
                      headers=bearer(a["access_token"]))
    assert old.status_code == 409

    assert accept(a)["needs_consent"] is False
    r = client.post("/call/initiate", json={"callee_phone": b["user"]["phone"], "caller_language": "hindi"},
                    headers=bearer(a["access_token"]))
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        rec = db.query(models.ConsentRecord).filter_by(user_id=a["user"]["id"]).one()
        assert rec.age_confirmed and rec.language == "kn" and rec.version == legal.CONSENT_VERSION


def test_yearly_reminder_and_new_versions(consent_on, monkeypatch):
    a = legacy_user()
    accept(a)
    with SessionLocal() as db:
        u = db.get(models.User, a["user"]["id"])
        u.consent_at = datetime.now(timezone.utc) - timedelta(days=400)
        db.commit()
    me = client.get("/users/me", headers=bearer(a["access_token"])).json()
    assert me["needs_consent"] is False and me["consent_reminder"] is True
    assert accept(a)["consent_reminder"] is False
    monkeypatch.setattr(legal, "CONSENT_VERSION", "2099-01-01")
    assert client.get("/users/me", headers=bearer(a["access_token"])).json()["needs_consent"] is True


# ── complaints ──────────────────────────────────────────────────
def test_complaint_from_the_app_gets_a_ticket_and_deadline():
    r = client.post("/grievances", json={"name": "Ravi", "phone": "9876500011", "category": "content",
                                         "description": "Someone threatened me on a call yesterday."})
    assert r.status_code == 201, r.text
    g = r.json()
    assert re.fullmatch(r"LC-[A-Z2-9]{8}", g["ticket"]) and g["status"] == "open"
    due = datetime.fromisoformat(g["due_at"]) - datetime.fromisoformat(g["created_at"])
    assert timedelta(hours=71) < due <= timedelta(hours=72, minutes=1)
    assert client.get(f"/grievances/{g['ticket']}", params={"contact": "+919876500011"}).status_code == 200
    assert client.get(f"/grievances/{g['ticket']}", params={"contact": "someone@else.in"}).status_code == 404

    for body, msg in (({"name": "Ravi", "category": "other", "description": "Some long text here"}, "email address or a mobile"),
                      ({"name": "Ravi", "email": "r@x.in", "category": "nope", "description": "Some long text here"}, "Choose"),
                      ({"name": "Ravi", "email": "r@x.in", "category": "other", "description": "short"}, "describe")):
        bad = client.post("/grievances", json=body)
        assert bad.status_code == 400 and msg in bad.json()["detail"], bad.text


def test_signed_in_complaints_are_listed_and_intimate_ones_are_due_in_a_day():
    a = legacy_user("Meera")
    r = client.post("/grievances", json={"category": "intimate", "description": "Someone is pretending to be me."},
                    headers=bearer(a["access_token"]))
    assert r.status_code == 201, r.text   # name and contact come from the account
    due = datetime.fromisoformat(r.json()["due_at"]) - datetime.fromisoformat(r.json()["created_at"])
    assert due <= timedelta(hours=24, minutes=1)
    mine = client.get("/users/me/grievances", headers=bearer(a["access_token"])).json()["grievances"]
    assert [g["ticket"] for g in mine] == [r.json()["ticket"]]


def test_website_complaint_form_and_status_page():
    r = client.post("/grievance", data={"name": "Kiran", "email": "kiran@example.in", "phone": "",
                                        "category": "payment", "description": "I was charged twice for 30 minutes.",
                                        "website": ""})
    assert r.status_code == 201 and "Your ticket number" in r.text
    ticket = re.search(r"LC-[A-Z2-9]{8}", r.text).group(0)
    status = client.post("/grievance/status", data={"ticket": ticket.lower(), "contact": "Kiran@Example.in"})
    assert status.status_code == 200 and "Received" in status.text and "gac.gov.in" in status.text
    assert client.post("/grievance/status", data={"ticket": ticket, "contact": "x@y.in"}).status_code == 404
    bot = client.post("/grievance", data={"name": "Bot", "email": "b@b.in", "category": "other",
                                          "description": "buy cheap stuff now!!", "website": "http://spam"})
    assert bot.status_code == 400
    err = client.post("/grievance", data={"name": "K", "email": "", "category": "other", "description": "x"})
    assert err.status_code == 400 and 'role="alert"' in err.text


# ── your data ───────────────────────────────────────────────────
def test_download_my_data():
    a, b = legacy_user("Anil"), legacy_user("Bhavya")
    accept(a)
    client.post("/call/initiate", json={"callee_phone": b["user"]["phone"], "caller_language": "kannada"},
                headers=bearer(a["access_token"]))
    r = client.get("/users/me/export", headers=bearer(a["access_token"]))
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert data["account"]["name"] == "Anil" and data["account"]["mobile_number"] == a["user"]["phone"]
    assert data["consent_history"][0]["version"] == legal.CONSENT_VERSION
    assert "never stores" in data["about"]


def test_deleting_keeps_registration_details_for_180_days_only():
    a = legacy_user("Gone Soon")
    phone = a["user"]["phone"]
    client.post("/grievances", json={"category": "other", "description": "A complaint before deleting."},
                headers=bearer(a["access_token"]))
    assert client.delete("/users/me", headers=bearer(a["access_token"])).status_code == 204
    with SessionLocal() as db:
        kept = db.query(models.DeletedAccount).filter_by(phone=phone).one()
        assert kept.name == "Gone Soon" and kept.deleted_by == "user"
        assert timedelta(days=179) < kept.purge_after.replace(tzinfo=timezone.utc) - datetime.now(timezone.utc) <= timedelta(days=180)
        assert db.query(models.Grievance).filter_by(user_id=a["user"]["id"]).count() == 0   # unlinked, not deleted
        kept.purge_after = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
        assert accounts.purge_expired(db) >= 1
        assert db.query(models.DeletedAccount).filter_by(phone=phone).count() == 0


@pytest.mark.skipif(not fe.available(), reason="Firebase Auth emulator not running")
def test_delete_page_sign_in_never_creates_an_account():
    phone = rand_phone()
    token = fe.sign_in_phone(phone)["idToken"]
    r = client.post("/auth/firebase", json={"id_token": token, "existing_only": True})
    assert r.status_code == 404
    with SessionLocal() as db:
        assert db.query(models.User).filter_by(phone=phone).count() == 0
    assert client.post("/auth/firebase", json={"id_token": token}).status_code == 200   # the app does create it
    again = client.post("/auth/firebase", json={"id_token": token, "existing_only": True})
    assert again.status_code == 200 and again.json()["user"]["phone"] == phone


# ── push messages for incoming calls ────────────────────────────
def test_incoming_calls_are_pushed_and_dead_tokens_dropped(monkeypatch):
    sent = []
    monkeypatch.setattr(push, "enabled", lambda: True)
    monkeypatch.setattr(push, "send", lambda token, data, ttl_seconds=60: sent.append((token, data)) or
                        ("unregistered" if token == "dead-token" else "sent"))
    a, b = legacy_user("Caller"), legacy_user("Callee")
    assert client.get("/users/me", headers=bearer(b["access_token"])).json()["push_ready"] is False
    r = client.put("/users/me/profile", json={"fcm_token": "token-b"}, headers=bearer(b["access_token"]))
    # The app then stops its background connection: rings come by push
    assert r.status_code == 200 and r.json()["push_ready"] is True
    r = client.post("/call/initiate", json={"callee_phone": b["user"]["phone"], "caller_language": "hindi"},
                    headers=bearer(a["access_token"]))
    assert r.status_code == 200
    assert sent and sent[-1][0] == "token-b" and sent[-1][1]["type"] == "incoming_call"
    assert sent[-1][1]["from_name"] == "Caller" and sent[-1][1]["room_id"] == r.json()["room_id"]
    assert "from_phone" not in sent[-1][1]   # not needed to ring, so not sent through Google

    # The same phone signs in to another account: the first one stops getting its rings
    c = legacy_user("Other")
    client.put("/users/me/profile", json={"fcm_token": "token-b"}, headers=bearer(c["access_token"]))
    with SessionLocal() as db:
        assert db.get(models.User, b["user"]["id"]).fcm_token is None
    # An uninstalled app's token is forgotten after the first failed push
    client.put("/users/me/profile", json={"fcm_token": "dead-token"}, headers=bearer(b["access_token"]))
    client.post("/call/initiate", json={"callee_phone": b["user"]["phone"], "caller_language": "hindi"},
                headers=bearer(a["access_token"]))
    with SessionLocal() as db:
        assert db.get(models.User, b["user"]["id"]).fcm_token is None
    # Signing out stops the rings too
    client.put("/users/me/profile", json={"fcm_token": "token-c2"}, headers=bearer(c["access_token"]))
    client.post("/auth/logout", headers=bearer(c["access_token"]))
    with SessionLocal() as db:
        assert db.get(models.User, c["user"]["id"]).fcm_token is None


def test_hate_speech_is_a_report_reason():
    assert "hate" in main.REPORT_REASONS


# ── admin panel ─────────────────────────────────────────────────
@pytest.fixture()
def admin(monkeypatch):
    if not fe.available():
        pytest.skip("Firebase Auth emulator not running")
    monkeypatch.setattr(config, "ADMIN_EMAILS", frozenset({ADMIN}))
    c = TestClient(main.app)
    token = fe.sign_in_google(uniq("admin"), ADMIN, "Owner")["idToken"]
    assert c.post("/admin/api/session", json={"id_token": token}, headers=H).status_code == 200
    return c


def test_admin_answers_complaints_within_their_deadlines(admin):
    r = client.post("/grievances", json={"name": "Latha", "email": "latha@example.in", "category": "intimate",
                                         "description": "Someone used my photo and name to call people."})
    ticket = r.json()["ticket"]
    lst = admin.get("/admin/api/grievances", headers=H).json()
    mine = next(g for g in lst["grievances"] if g["ticket"] == ticket)
    assert mine["status"] == "open" and mine["overdue"] is False and 0 < mine["seconds_left"] <= 24 * 3600
    over = admin.get("/admin/api/overview", headers=H).json()
    assert over["grievances_open"] >= 1

    # closing needs an answer for the person
    no = admin.post(f"/admin/api/grievances/{mine['id']}", json={"status": "resolved"}, headers=H)
    assert no.status_code == 400
    ok = admin.post(f"/admin/api/grievances/{mine['id']}", json={"status": "resolved",
                    "response": "We suspended the account that used your photo."}, headers=H)
    assert ok.status_code == 200 and ok.json()["status"] == "resolved" and ok.json()["handled_by"] == ADMIN
    seen = client.get(f"/grievances/{ticket}", params={"contact": "latha@example.in"}).json()
    assert seen["status"] == "resolved" and "suspended" in seen["response"]
    audit = admin.get("/admin/api/audit", headers=H).json()
    assert any(a["action"] == "grievance_resolved" for a in audit["actions"])

    # overdue ones show up as overdue
    with SessionLocal() as db:
        g = db.query(models.Grievance).filter_by(ticket=ticket).one()
        g.status, g.due_at = "open", datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()
    od = admin.get("/admin/api/grievances?status=overdue", headers=H).json()
    assert any(x["ticket"] == ticket and x["overdue"] for x in od["grievances"]) and od["counts"]["overdue"] >= 1


def test_admin_export_deleted_archive_and_checklist(admin):
    a = legacy_user("Export Me")
    r = admin.post(f"/admin/api/users/{a['user']['id']}/export", json={"reason": "Police notice 12/2027"}, headers=H)
    assert r.status_code == 200 and r.json()["account"]["name"] == "Export Me"
    detail = admin.get(f"/admin/api/users/{a['user']['id']}", headers=H).json()
    assert detail["consent"]["version"] is None and detail["push_registered"] is False
    assert any(x["action"] == "export" and x["details"] == "Police notice 12/2027" for x in detail["admin_actions"])

    assert admin.post(f"/admin/api/users/{a['user']['id']}/delete", json={"reason": "Asked by email"}, headers=H).status_code == 200
    gone = admin.get("/admin/api/deleted", params={"q": a["user"]["phone"]}, headers=H).json()["accounts"]
    assert gone and gone[0]["name"] == "Export Me" and gone[0]["deleted_by"] == f"admin:{ADMIN}"

    checklist = admin.get("/admin/api/server", headers=H).json()["checklist"]
    items = {c["item"]: c for c in checklist}
    assert "Business details on the public pages" in items and "Incoming calls by push message" in items
    assert items["Consent screen"]["ok"] is False   # the test suite turns it off
