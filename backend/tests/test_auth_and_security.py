import uuid

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import firebase_emulator as fe
import main
from phone_utils import to_e164

client = TestClient(main.app)
needs_emulator = pytest.mark.skipif(not fe.available(), reason="Firebase Auth emulator not running")


def uniq(prefix="u"):
    return f"{prefix}{uuid.uuid4().hex[:8]}"


def rand_phone():
    return "+9198" + str(uuid.uuid4().int)[:8]


def exchange(id_token, **extra):
    return client.post("/auth/firebase", json={"id_token": id_token, **extra})


def auth(token):
    return {"Authorization": f"Bearer {token}"}


# ── phone number normalisation ──────────────────────────────────
@pytest.mark.parametrize("raw", ["9876543210", "98765 43210", "09876543210", "919876543210",
                                 "+91 98765-43210", "0091 9876543210"])
def test_indian_numbers_normalise_to_e164(raw):
    assert to_e164(raw) == "+919876543210"


@pytest.mark.parametrize("raw", ["", "12345", "abcdefghij", "+12", "5876543210"])
def test_invalid_numbers_rejected(raw):
    assert to_e164(raw) is None


# ── email + password (Firebase) ─────────────────────────────────
@needs_emulator
def test_email_signup_requires_verified_email_then_logs_in():
    email, pw = f"{uniq()}@example.com", "Secret123"
    signup = fe.sign_up_email(email, pw)
    r = exchange(signup["idToken"], name="Asha", preferred_language="marathi")
    assert r.status_code == 403 and "verify your email" in r.json()["detail"]

    fe.verify_email(signup["idToken"], email)
    r = exchange(fe.sign_in_email(email, pw)["idToken"], name="Asha", preferred_language="marathi")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["is_new_user"] and not body["needs_profile"] and body["needs_phone"]
    assert body["user"]["email"] == email and body["user"]["preferred_language"] == "marathi"
    me = client.get("/users/me", headers=auth(body["access_token"]))
    assert me.status_code == 200 and me.json()["name"] == "Asha"


@needs_emulator
def test_forgot_password_then_same_account():
    email = f"{uniq()}@example.com"
    signup = fe.sign_up_email(email, "OldPass123")
    fe.verify_email(signup["idToken"], email)
    first = exchange(fe.sign_in_email(email, "OldPass123")["idToken"]).json()

    fe.forgot_password(email, "NewPass456")
    with pytest.raises(RuntimeError):
        fe.sign_in_email(email, "OldPass123")
    again = exchange(fe.sign_in_email(email, "NewPass456")["idToken"]).json()
    assert again["user"]["id"] == first["user"]["id"] and not again["is_new_user"]


# ── Google ──────────────────────────────────────────────────────
@needs_emulator
def test_google_sign_in_creates_then_reuses_account():
    sub, email = uniq("g"), f"{uniq()}@gmail.com"
    first = exchange(fe.sign_in_google(sub, email, "Ravi Kumar")["idToken"]).json()
    assert first["is_new_user"] and first["needs_profile"]
    assert first["user"]["name"] == "Ravi Kumar" and first["user"]["auth_provider"] == "google.com"
    second = exchange(fe.sign_in_google(sub, email)["idToken"]).json()
    assert second["user"]["id"] == first["user"]["id"] and not second["is_new_user"]


# ── mobile number + OTP ─────────────────────────────────────────
@needs_emulator
def test_phone_otp_sign_in_gives_verified_number():
    phone = rand_phone()
    body = exchange(fe.sign_in_phone(phone)["idToken"], name="Meena", preferred_language="tamil").json()
    assert body["user"]["phone"] == phone and body["user"]["phone_verified"]
    assert body["user"]["email"] is None and not body["needs_phone"]


@needs_emulator
def test_link_verified_phone_to_google_account():
    g = fe.sign_in_google(uniq("g"), f"{uniq()}@gmail.com")
    before = exchange(g["idToken"]).json()
    assert before["needs_phone"]
    phone = rand_phone()
    linked = fe.sign_in_phone(phone, link_to_id_token=g["idToken"])
    after = exchange(linked["idToken"]).json()
    assert after["user"]["id"] == before["user"]["id"]
    assert after["user"]["phone"] == phone and after["user"]["phone_verified"] and not after["needs_phone"]


@needs_emulator
def test_profile_cannot_set_unverified_phone_for_firebase_users():
    body = exchange(fe.sign_in_phone(rand_phone())["idToken"]).json()
    r = client.put("/users/me/profile", json={"phone": "9876543210"}, headers=auth(body["access_token"]))
    assert r.status_code == 400
    r = client.put("/users/me/profile", json={"name": "Sunita", "preferred_language": "gujarati"},
                   headers=auth(body["access_token"]))
    assert r.status_code == 200 and r.json()["name"] == "Sunita"


# ── migrating old (legacy) accounts ─────────────────────────────
def legacy_register(email, phone=None, password="Legacy123"):
    r = client.post("/auth/register", json={"name": "Old User", "email": email, "phone": phone,
                                            "password": password, "preferred_language": "hindi"})
    assert r.status_code == 201, r.text
    return r.json()


@needs_emulator
def test_verified_email_takes_over_legacy_account_and_closes_old_password():
    email = f"{uniq()}@example.com"
    legacy = legacy_register(email)
    signup = fe.sign_up_email(email, "Brand9New")
    fe.verify_email(signup["idToken"], email)
    body = exchange(fe.sign_in_email(email, "Brand9New")["idToken"]).json()
    assert body["user"]["id"] == legacy["user"]["id"]
    # old session and old password no longer work
    assert client.get("/users/me", headers=auth(legacy["access_token"])).status_code == 401
    assert client.post("/auth/login", json={"email": email, "password": "Legacy123"}).status_code == 400


@needs_emulator
def test_otp_owner_takes_over_number_claimed_without_proof():
    phone = rand_phone()
    squatter = legacy_register(f"{uniq()}@example.com", phone=phone)
    owner = exchange(fe.sign_in_phone(phone)["idToken"]).json()
    assert owner["user"]["phone"] == phone and owner["user"]["phone_verified"]
    # the unverified claimant's password and sessions are dead
    assert client.get("/users/me", headers=auth(squatter["access_token"])).status_code == 401


# ── bad tokens ──────────────────────────────────────────────────
def test_garbage_firebase_token_rejected():
    assert exchange("not-a-real-token").status_code == 401


# ── calls: authorisation ────────────────────────────────────────
@pytest.fixture
def two_users_and_call():
    a = legacy_register(f"{uniq()}@example.com", phone=rand_phone())
    b = legacy_register(f"{uniq()}@example.com", phone=rand_phone())
    r = client.post("/call/initiate", json={"callee_phone": b["user"]["phone"], "caller_language": "hindi"},
                    headers=auth(a["access_token"]))
    assert r.status_code == 200, r.text
    return a, b, r.json()["room_id"]


def test_call_lookup_accepts_local_number_format():
    b = legacy_register(f"{uniq()}@example.com", phone="+919876511122")
    a = legacy_register(f"{uniq()}@example.com", phone="+919876511133")
    r = client.get("/users/phone/98765 11122", headers=auth(a["access_token"]))
    assert r.status_code == 200 and r.json()["id"] == b["user"]["id"]


def test_room_ids_are_unguessable(two_users_and_call):
    _, _, room = two_users_and_call
    assert room.startswith("call_") and len(room) >= 25


def test_outsider_cannot_join_call_room(two_users_and_call):
    _, _, room = two_users_and_call
    outsider = legacy_register(f"{uniq()}@example.com")
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect(f"/ws/{room}?token={outsider['access_token']}") as ws:
            ws.receive_text()
    assert e.value.code == 4003


def test_participants_join_and_reconnect_keeps_seat(two_users_and_call):
    a, b, room = two_users_and_call
    with client.websocket_connect(f"/ws/{room}?token={a['access_token']}") as wa:
        wa.send_text('{"language": "hindi"}')
        assert wa.receive_json()["slot"] == "user_a"
        with client.websocket_connect(f"/ws/{room}?token={b['access_token']}") as wb:
            wb.send_text('{"language": "tamil"}')
            assert wb.receive_json()["slot"] == "user_b"
            assert wa.receive_json()["type"] == "peer_joined"
            # B's network drops and B reconnects while the old socket is still registered
            with client.websocket_connect(f"/ws/{room}?token={b['access_token']}") as wb2:
                wb2.send_text('{"language": "tamil"}')
                assert wb2.receive_json()["slot"] == "user_b"


def test_hanging_up_tells_the_other_person(two_users_and_call):
    a, b, room = two_users_and_call
    with client.websocket_connect(f"/ws/{room}?token={a['access_token']}") as wa:
        wa.send_text('{"language": "hindi"}')
        wa.receive_json()
        with client.websocket_connect(f"/ws/{room}?token={b['access_token']}") as wb:
            wb.send_text('{"language": "marathi"}')
            wb.receive_json()
            assert wa.receive_json()["type"] == "peer_joined"
        # B pressed End (normal close): A's screen must not stay in a dead call
        msg = wa.receive_json()
        while msg.get("type") in ("minutes", "minutes_low"):   # the caller's minutes left, during the call
            msg = wa.receive_json()
        assert msg == {"type": "peer_left"}


def test_logged_out_token_refused_on_websockets(two_users_and_call):
    a, _, room = two_users_and_call
    assert client.post("/auth/logout", headers=auth(a["access_token"])).status_code == 200
    for url in (f"/notify?token={a['access_token']}", f"/ws/{room}?token={a['access_token']}"):
        with pytest.raises(WebSocketDisconnect) as e:
            with client.websocket_connect(url) as ws:
                ws.receive_text()
        assert e.value.code == 4001


def test_cannot_forge_call_history(two_users_and_call):
    a, b, room = two_users_and_call
    outsider = legacy_register(f"{uniq()}@example.com")
    record = {"room_id": room, "caller_id": a["user"]["id"], "callee_id": b["user"]["id"],
              "caller_name": "A", "callee_name": "B", "caller_language": "hindi",
              "callee_language": "tamil", "duration_seconds": 10}
    assert client.post("/call/record", json=record, headers=auth(outsider["access_token"])).status_code == 403
    assert client.post("/call/record", json=record, headers=auth(a["access_token"])).json()["status"] == "saved"
    assert client.post("/call/record", json=record, headers=auth(b["access_token"])).json()["status"] == "already saved"


# ── translation failure is shown, never spoken in the wrong language ──
def test_translation_failure_is_flagged(monkeypatch):
    import asyncio

    monkeypatch.setattr(main, "transcribe_audio", lambda audio, lang: "नमस्ते")
    monkeypatch.setattr(main, "translate_text", lambda text, s, t: None)
    spoken = []
    monkeypatch.setattr(main, "synthesize_speech", lambda text, lang: spoken.append(text) or b"mp3")

    class FakeWS:
        sent = []

        async def send_text(self, t):
            self.sent.append(t)

    ws = FakeWS()
    asyncio.run(main.run_pipeline(b"\x00" * 3200, "hindi", "tamil", ws))
    import json
    msg = json.loads(ws.sent[0])
    assert msg["error"] == "translation_unavailable" and msg["translated"] == "" and msg["audio_b64"] == ""
    assert spoken == []


# ── languages not ready for calls are "coming soon", everywhere ──
def test_languages_endpoint_separates_coming_soon():
    data = client.get("/languages").json()
    assert "hindi" in data["languages"] and "punjabi" in data["languages"]
    assert len(data["languages"]) == 11
    assert set(data["coming_soon"]) == {"odia", "assamese", "maithili", "konkani", "sindhi", "sanskrit"}
    assert not set(data["languages"]) & set(data["coming_soon"])


def test_coming_soon_language_cannot_be_chosen_or_called_in(two_users_and_call):
    a, b, _ = two_users_and_call
    r = client.put("/users/me/profile", json={"preferred_language": "odia"}, headers=auth(a["access_token"]))
    assert r.status_code == 400 and "coming soon" in r.json()["detail"]
    assert client.put("/users/me/profile", json={"preferred_language": "punjabi"},
                      headers=auth(a["access_token"])).status_code == 200
    r = client.post("/call/initiate", json={"callee_phone": b["user"]["phone"], "caller_language": "maithili"},
                    headers=auth(a["access_token"]))
    assert r.status_code == 400 and "coming soon" in r.json()["detail"]


def test_punjabi_gets_its_own_voice(monkeypatch):
    import tts_service
    calls = []

    def fake_speak(text, lang_code):
        calls.append(lang_code)
        return b"mp3"

    monkeypatch.setattr(tts_service, "_speak", fake_speak)
    assert tts_service.synthesize_speech("ਸਤ ਸ੍ਰੀ ਅਕਾਲ", "punjabi") == b"mp3"
    # gTTS's own list lacks Punjabi; with its check on, the app fell back to a Hindi voice
    assert calls == ["pa"]


@needs_emulator
def test_otp_sign_up_comes_with_free_minutes_once_per_number():
    import config
    phone = rand_phone()
    first = exchange(fe.sign_in_phone(phone)["idToken"], name="Ravi", preferred_language="kannada").json()
    assert first["user"]["balance_seconds"] == config.FREE_MINUTES * 60
    # A Google account that never verified a number has none, until it links one
    google = exchange(fe.sign_in_google(uniq("sub"), f"{uniq()}@gmail.com")["idToken"]).json()
    assert google["user"]["balance_seconds"] == 0
    # Deleting the account and signing up again with the same number: no second batch
    assert client.delete("/users/me", headers=auth(first["access_token"])).status_code == 204
    again = exchange(fe.sign_in_phone(phone)["idToken"], name="Ravi", preferred_language="kannada").json()
    assert again["user"]["balance_seconds"] == 0
