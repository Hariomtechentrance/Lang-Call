"""Speech recognition: Google's web speech service (the one Chrome's voice input uses).

Called directly over the shared, certificate-checked connection pool (speech_http). The
SpeechRecognition library it replaces sent call audio over plain, unencrypted HTTP and opened
a new connection for every sentence. That library is still used for one thing: it ships the
FLAC encoder the service needs.
"""
import json
import logging

import speech_recognition as sr

import config
import speech_http
from languages import get_stt_code

logger = logging.getLogger(__name__)

STT_URL = speech_http.STT_HOST + "speech-api/v2/recognize"
# The public key of Chrome's speech input (the same one the SpeechRecognition library uses)
STT_KEY = "AIzaSyBOti4mM-6x9WDnZIjIeyEU21OpBXqWBgw"
TIMEOUT = 10
SAMPLE_RATE = 16000


def _flac(pcm: bytes) -> bytes:
    return sr.AudioData(pcm, SAMPLE_RATE, 2).get_flac_data(convert_rate=SAMPLE_RATE, convert_width=2)


def parse_response(body: str) -> str:
    """The service answers with one JSON object per line; the first non-empty result has the
    alternatives, most likely first."""
    for line in body.splitlines():
        line = line.strip()
        if not line:
            continue
        for result in json.loads(line).get("result") or []:
            for alternative in result.get("alternative") or []:
                text = (alternative.get("transcript") or "").strip()
                if text:
                    return text
    return ""


def transcribe_audio(audio_bytes: bytes, language: str) -> str:
    """Raw PCM16 audio (16 kHz mono) → text, in any of the app's languages. "" = nothing understood."""
    lang_code = get_stt_code(language)
    try:
        r = speech_http.request(
            "POST", STT_URL,
            params={"client": "chromium", "lang": lang_code, "key": STT_KEY, "pFilter": 0},
            data=_flac(audio_bytes),
            headers={"Content-Type": f"audio/x-flac; rate={SAMPLE_RATE}"},
            timeout=TIMEOUT,
        )
        r.raise_for_status()
        text = parse_response(r.text)
    except Exception as e:
        logger.error(f"[STT] {language} ({lang_code}) request error: {type(e).__name__}: {e}")
        return ""
    if text and config.LOG_TRANSCRIPTS:   # what people say is personal data: off in production
        logger.info(f"[STT] {language} ({lang_code}): {text}")
    return text
