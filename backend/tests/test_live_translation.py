"""Live call translation: sentence cutting, translation fallbacks, what each side receives."""
import asyncio
import json
import math
import random
import struct

import main
import translate_service
from vad import UtteranceSegmenter


def _noise(seconds: float, level: float = 60) -> bytes:
    rnd = random.Random(1)
    return b"".join(struct.pack("<h", int(rnd.gauss(0, level))) for _ in range(int(16000 * seconds)))


def _voice(seconds: float, amplitude: int = 3000) -> bytes:
    # A 220 Hz tone stands in for a voice: loud and continuous
    return b"".join(struct.pack("<h", int(amplitude * math.sin(2 * math.pi * 220 * i / 16000)))
                    for i in range(int(16000 * seconds)))


def _stream(seg: UtteranceSegmenter, audio: bytes, chunk: int = 3200):
    out = []
    for i in range(0, len(audio), chunk):    # 100 ms pieces, like the phone sends
        out += seg.feed(audio[i:i + chunk])
    return out


# ── sentence cutting ──────────────────────────────────────────────
def test_two_sentences_with_a_pause_become_two_utterances():
    seg = UtteranceSegmenter()
    out = _stream(seg, _noise(1) + _voice(2) + _noise(1.5) + _voice(1.5) + _noise(1))
    assert len(out) == 2
    # each holds its whole sentence (plus a little lead-in and trailing pause)
    assert 2.0 <= len(out[0]) / 32000 <= 3.2
    assert 1.5 <= len(out[1]) / 32000 <= 2.7


def test_short_pause_inside_a_sentence_does_not_split_it():
    seg = UtteranceSegmenter()
    out = _stream(seg, _noise(1) + _voice(1) + _noise(0.3) + _voice(1) + _noise(1))
    assert len(out) == 1


def test_background_noise_and_clicks_are_not_sentences():
    seg = UtteranceSegmenter()
    assert _stream(seg, _noise(3) + _voice(0.06) + _noise(2)) == []
    assert seg.flush() is None


def test_long_monologue_is_cut_so_the_listener_is_not_kept_waiting():
    seg = UtteranceSegmenter(max_ms=5000)
    out = _stream(seg, _voice(12))
    assert len(out) == 2 and all(len(u) / 32000 <= 5.1 for u in out)


def test_odd_sized_chunks_lose_no_audio():
    seg = UtteranceSegmenter()
    out = _stream(seg, _noise(1) + _voice(2) + _noise(1.5), chunk=1234)
    assert len(out) == 1 and len(out[0]) % 960 == 0


# ── translation fallbacks ─────────────────────────────────────────
def test_translation_falls_back_when_a_provider_is_rate_limited(monkeypatch):
    calls = []

    def blocked(text, s, t):
        calls.append("blocked")
        raise RuntimeError("429 Too Many Requests")

    def working(text, s, t):
        calls.append("working")
        return "माझे नाव रवी आहे"

    monkeypatch.setattr(translate_service, "PROVIDERS", [("blocked", blocked), ("working", working)])
    monkeypatch.setattr(translate_service, "_skip_until", {})
    assert translate_service.translate_text("मेरा नाम रवि है", "hindi", "marathi") == "माझे नाव रवी आहे"
    # the blocked one now waits out its cool-down: the next sentence goes straight to the working one
    assert translate_service.translate_text("और", "hindi", "marathi") == "माझे नाव रवी आहे"
    assert calls == ["blocked", "working", "working"]


def test_translation_returns_none_when_every_provider_fails(monkeypatch):
    def broken(text, s, t):
        raise RuntimeError("down")

    monkeypatch.setattr(translate_service, "PROVIDERS", [("a", broken), ("b", broken)])
    monkeypatch.setattr(translate_service, "_skip_until", {})
    assert translate_service.translate_text("नमस्ते", "hindi", "tamil") is None


def test_same_language_is_not_sent_anywhere(monkeypatch):
    monkeypatch.setattr(translate_service, "PROVIDERS", [])
    assert translate_service.translate_text("नमस्ते", "hindi", "hindi") == "नमस्ते"


# ── what each side of the call receives ───────────────────────────
class FakeWS:
    def __init__(self):
        self.sent = []

    async def send_text(self, t):
        self.sent.append(json.loads(t))


def test_listener_gets_translated_voice_and_speaker_sees_what_was_heard(monkeypatch):
    monkeypatch.setattr(main, "transcribe_audio", lambda audio, lang: "मेरा नाम रवि है")
    monkeypatch.setattr(main, "translate_text", lambda text, s, t: "माझे नाव रवी आहे")
    monkeypatch.setattr(main, "synthesize_speech", lambda text, lang: b"mp3")
    listener, speaker = FakeWS(), FakeWS()
    asyncio.run(main.run_pipeline(b"\x00" * 3200, "hindi", "marathi", listener, speaker_ws=speaker))
    # the words first (readable while the voice is made), then the voice
    assert listener.sent == [{"type": "caption", "original": "मेरा नाम रवि है", "translated": "माझे नाव रवी आहे"},
                             {"type": "audio", "original": "मेरा नाम रवि है",
                              "translated": "माझे नाव रवी आहे", "audio_b64": "bXAz"}]
    assert speaker.sent == [{"type": "you_said", "original": "मेरा नाम रवि है",
                             "translated": "माझे नाव रवी आहे"}]


def test_speaker_is_told_when_nothing_was_understood(monkeypatch):
    monkeypatch.setattr(main, "transcribe_audio", lambda audio, lang: "")
    listener, speaker = FakeWS(), FakeWS()
    asyncio.run(main.run_pipeline(b"\x00" * 3200, "hindi", "marathi", listener, speaker_ws=speaker))
    assert listener.sent == []
    assert speaker.sent == [{"type": "you_said", "original": "", "translated": ""}]
