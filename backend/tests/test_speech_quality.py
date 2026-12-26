"""How sentences are spoken, and how the speech services are called (no network)."""
import threading
import time

import pytest

import speech_http
import stt_service
import translate_service
import tts_service
from speech_text import speakable


# ── what the voice is given to read ───────────────────────────────
@pytest.mark.parametrize("text, language, spoken", [
    # speech recognition writes "five o'clock" as 5:00; voices then add "in the morning"
    ("நான் 5:00 மணிக்கு வருவேன்", "tamil", "நான் 5 மணிக்கு வருவேன்"),
    ("میں 5:30 پر آؤں گا۔", "urdu", "میں 5 30 پر آؤں گا۔"),
    # phone numbers and codes digit by digit, not "nine thousand crore…"
    ("मेरा नंबर 98765 43210 है", "hindi", "मेरा नंबर 9 8 7 6 5, 4 3 2 1 0 है"),
    ("मेरा नंबर 9876543210 है", "hindi", "मेरा नंबर 9 8 7 6 5, 4 3 2 1 0 है"),
    ("OTP হল 482913", "bengali", "OTP হল 4 8 2 9 1 3"),
    ("ओटीपी है 4829", "hindi", "ओटीपी है 4 8 2 9"),
    ("मेरा आधार 1234 5678 9012 है", "hindi", "मेरा आधार 1 2 3 4, 5 6 7 8, 9 0 1 2 है"),
    ("९८७६५४३२१० नंबर", "nepali", "९ ८ ७ ६ ५, ४ ३ २ १ ० नंबर"),
    # amounts are read as amounts, with the rupee word after them as people say it
    ("इसकी कीमत ₹1500 है", "hindi", "इसकी कीमत 1500 रुपये है"),
    ("விலை ₹1,50,000", "tamil", "விலை 1,50,000 ரூபாய்"),
    ("₹1500000 दो", "hindi", "1500000 रुपये दो"),
    ("मी उद्या ५:०० वाजता येईन", "marathi", "मी उद्या ५ वाजता येईन"),
    ("আমি আগামীকাল 5:00 এ আসব", "bengali", "আমি আগামীকাল 5টায় আসব"),
    ("എൻ്റെ ഒടിപി 482913 ആണ്", "malayalam", "എൻ്റെ ഒടിപി 4 8 2 9 1 3 ആണ്"),
    ("ஓ டி பி 4829 சொல்லுங்கள்", "tamil", "ஓ டி பி 4 8 2 9 சொல்லுங்கள்"),
    # the Urdu voice reads digits correctly only as words
    ("OTP 482913 ہے۔", "urdu", "OTP چار آٹھ دو نو ایک تین ہے۔"),
    ("میرا نمبر 98765 43210 ہے۔", "urdu",
     "میرا نمبر نو آٹھ سات چھ پانچ، چار تین دو ایک صفر ہے۔"),
    # ordinary numbers are left alone
    ("3.5 किलो, 2025 में, 1,500 लोग, 5 बजे", "hindi", "3.5 किलो, 2025 में, 1,500 लोग, 5 बजे"),
])
def test_numbers_are_spoken_as_meant(text, language, spoken):
    assert speakable(text, language) == spoken


def test_long_text_is_split_for_the_voice_service_at_sentence_ends():
    text = "यह पहला वाक्य है जो काफी लंबा है और इसमें बहुत सारे शब्द हैं। " * 4
    parts = tts_service.split_text(text)
    assert all(len(p) <= tts_service.MAX_CHARS for p in parts)
    assert " ".join(parts) == text.strip()
    assert all(p.endswith("।") for p in parts)


def test_long_text_parts_are_fetched_together_and_joined_in_order(monkeypatch):
    in_flight, peak = [0], [0]
    lock = threading.Lock()

    def fake_speak(text, lang):
        with lock:
            in_flight[0] += 1
            peak[0] = max(peak[0], in_flight[0])
        time.sleep(0.2)
        with lock:
            in_flight[0] -= 1
        return text.split()[0].encode()

    monkeypatch.setattr(tts_service, "_speak", fake_speak)
    sentence = "एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस।"
    start = time.monotonic()
    audio = tts_service.synthesize_speech(" ".join([sentence] * 3), "hindi")
    assert peak[0] >= 2 and time.monotonic() - start < 0.5     # not one after another
    assert audio == "एक".encode() * 3


def test_short_phrases_are_voiced_once(monkeypatch):
    calls = []
    monkeypatch.setattr(tts_service, "_speak", lambda t, l: calls.append(t) or b"mp3")
    for _ in range(3):
        assert tts_service.synthesize_speech("ठीक है", "hindi") == b"mp3"
    assert calls == ["ठीक है"]


def test_non_devanagari_text_is_not_read_by_a_hindi_voice(monkeypatch):
    def broken(t, lang):
        raise RuntimeError("down")
    monkeypatch.setattr(tts_service, "_speak", broken)
    assert tts_service.synthesize_speech("வணக்கம்", "tamil") == b""


# ── speech recognition replies ────────────────────────────────────
def test_recognition_reply_is_parsed():
    body = '{"result":[]}\n{"result":[{"alternative":[{"transcript":"नमस्ते आप कैसे हैं","confidence":0.9},' \
           '{"transcript":"नमस्ते"}],"final":true}],"result_index":0}\n'
    assert stt_service.parse_response(body) == "नमस्ते आप कैसे हैं"
    assert stt_service.parse_response('{"result":[]}\n') == ""
    assert stt_service.parse_response("") == ""


def test_recognition_uses_https():
    assert stt_service.STT_URL.startswith("https://")
    assert tts_service.TTS_URL.startswith("https://")
    assert speech_http.session.verify is True


# ── translation: slow providers are raced, short phrases remembered ──
def test_a_slow_translation_provider_is_raced(monkeypatch):
    def slow(text, s, t):
        time.sleep(3)
        return "धीमा"

    def quick(text, s, t):
        return "तेज़"

    monkeypatch.setattr(translate_service, "PROVIDERS", [("slow", slow), ("quick", quick)])
    monkeypatch.setattr(translate_service, "_skip_until", {})
    monkeypatch.setattr(translate_service, "HEDGE_AFTER", 0.2)
    start = time.monotonic()
    assert translate_service.translate_text("एक लंबा वाक्य", "marathi", "hindi") == "तेज़"
    assert time.monotonic() - start < 1
    assert "slow" not in translate_service._skip_until     # slow is not broken: no cool-down


def test_short_phrases_are_translated_once(monkeypatch):
    calls = []
    monkeypatch.setattr(translate_service, "PROVIDERS", [("p", lambda t, s, g: calls.append(t) or "होय")])
    monkeypatch.setattr(translate_service, "_skip_until", {})
    for _ in range(3):
        assert translate_service.translate_text("हाँ", "hindi", "marathi") == "होय"
    assert calls == ["हाँ"]


def test_long_sentences_are_not_kept(monkeypatch):
    monkeypatch.setattr(translate_service, "PROVIDERS", [("p", lambda t, s, g: "x")])
    monkeypatch.setattr(translate_service, "_skip_until", {})
    translate_service.translate_text("मेरा बैंक खाता नंबर और पता यह है, कृपया किसी को मत बताना", "hindi", "tamil")
    assert translate_service._cache == {}
