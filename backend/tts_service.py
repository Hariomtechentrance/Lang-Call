import io
import logging
from gtts import gTTS
from languages import get_tts_code

logger = logging.getLogger(__name__)


def _speak(text: str, lang_code: str) -> bytes:
    # lang_check=False: gTTS's built-in language list is out of date (it lacks Punjabi, which
    # Google's voice service speaks), and with the check on it raises instead of trying
    tts = gTTS(text=text, lang=lang_code, slow=False, lang_check=False)
    buf = io.BytesIO()
    tts.write_to_fp(buf)
    return buf.getvalue()


def synthesize_speech(text: str, language: str) -> bytes:
    if not text.strip():
        return b""

    lang_code = get_tts_code(language)
    try:
        return _speak(text, lang_code)
    except Exception as e:
        logger.error(f"[TTS] {language} ({lang_code}) error: {e}")
        if lang_code == "hi":
            return b""
        # Fallback: a Hindi voice (fine for Devanagari text; poor for other scripts)
        try:
            return _speak(text, "hi")
        except Exception:
            return b""
