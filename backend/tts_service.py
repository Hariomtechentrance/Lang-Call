"""The listener's voice: Google Translate's text-to-speech, the voice gTTS uses.

Requests go over the shared, certificate-checked connection pool (speech_http) instead of
through gTTS, which opened a new connection for every request (+0.3 s) with certificate checks
turned off. Long sentences are split where the service requires (100 characters) and the parts
are fetched at the same time, not one after another. Before speaking, numbers, times and
amounts are rewritten so each voice reads them as meant (speech_text).
"""
import base64
import json
import logging
import re
import threading
import urllib.parse
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from typing import List

import speech_http
from languages import get_tts_code
from speech_text import speakable

logger = logging.getLogger(__name__)

TTS_URL = speech_http.TTS_HOST + "_/TranslateWebserverUi/data/batchexecute"
HEADERS = {
    "Referer": speech_http.TTS_HOST,
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/120.0 Safari/537.36",
    "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
}
TIMEOUT = 8
MAX_CHARS = 100          # the service refuses longer text in one request
_AUDIO = re.compile(r'jQ1olc","\[\\"([A-Za-z0-9+/=]*)\\"]')
_parts_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="tts-part")

# Short, common phrases ("हाँ", "ठीक है", "नमस्ते") are said again and again: keep their audio.
# Only short ones, so the cache holds greetings and replies, not what people tell each other.
CACHE_MAX_CHARS = 40
CACHE_SIZE = 500
_cache: "OrderedDict[tuple, bytes]" = OrderedDict()
_cache_lock = threading.Lock()


def split_text(text: str, limit: int = MAX_CHARS) -> List[str]:
    """Pieces of at most `limit` characters, cut at sentence ends, then commas, then spaces."""
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    for pattern in (r"(?<=[.!?।॥؟۔])\s+", r"(?<=[,;:،])\s+", r"\s+"):
        pieces = [p for p in re.split(pattern, text) if p]
        if len(pieces) > 1:
            out, cur = [], ""
            for p in pieces:
                if cur and len(cur) + 1 + len(p) > limit:
                    out.append(cur)
                    cur = p
                else:
                    cur = f"{cur} {p}" if cur else p
            out.append(cur)
            return [q for piece in out for q in split_text(piece, limit)]
    return [text[i:i + limit] for i in range(0, len(text), limit)]   # one enormous word


def _speak(text: str, lang_code: str) -> bytes:
    rpc = [[["jQ1olc", json.dumps([text, lang_code, None, "null"], separators=(",", ":")), None, "generic"]]]
    body = "f.req=" + urllib.parse.quote(json.dumps(rpc, separators=(",", ":"))) + "&"
    r = speech_http.request("POST", TTS_URL, data=body, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    m = _AUDIO.search(r.text)
    if not m or not m.group(1):
        raise RuntimeError("the voice service sent no audio")
    return base64.b64decode(m.group(1))


def _speak_all(text: str, lang_code: str) -> bytes:
    parts = split_text(text)
    if len(parts) == 1:
        return _speak(parts[0], lang_code)
    # MP3 frames can simply be joined: the parts play one after the other
    return b"".join(_parts_pool.map(lambda p: _speak(p, lang_code), parts))


def _cached_speak(text: str, lang_code: str) -> bytes:
    if len(text) > CACHE_MAX_CHARS:
        return _speak_all(text, lang_code)
    key = (lang_code, text)
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    audio = _speak_all(text, lang_code)
    with _cache_lock:
        _cache[key] = audio
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return audio


def synthesize_speech(text: str, language: str) -> bytes:
    spoken = speakable(text, language)
    if not spoken.strip():
        return b""

    lang_code = get_tts_code(language)
    try:
        return _cached_speak(spoken, lang_code)
    except Exception as e:
        logger.error(f"[TTS] {language} ({lang_code}) error: {type(e).__name__}: {e}")
        # A Hindi voice can stand in for another Devanagari language; for other scripts it would
        # read nothing useful, so the listener just gets the caption
        if lang_code == "hi" or not re.search(r"[\u0900-\u097F]", spoken):
            return b""
        try:
            return _cached_speak(spoken, "hi")
        except Exception:
            return b""
