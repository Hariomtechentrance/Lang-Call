"""Text translation with fallbacks.

Free translation endpoints rate-limit by IP address (HTTP 429 "too many requests"),
so one provider failing must not stop a call. Providers are tried in order; one that
fails is skipped for a short cool-down so every sentence doesn't wait on it again.

These are free, unofficial endpoints: fine for development and demos. For production
switch to a paid API with an SLA (Google Cloud Translation or Sarvam AI).
"""
import logging
import time
from typing import Callable, Dict, List, Optional, Tuple

import requests
from deep_translator import GoogleTranslator

from languages import get_tr_code

logger = logging.getLogger(__name__)

TIMEOUT = 6           # seconds per provider attempt
COOLDOWN = 60         # seconds to skip a provider after it fails

_session = requests.Session()
_session.headers["User-Agent"] = "Mozilla/5.0 (LangCall)"


def _google_gtx(text: str, src: str, tgt: str) -> str:
    r = _session.get(
        "https://translate.googleapis.com/translate_a/single",
        params={"client": "gtx", "sl": src, "tl": tgt, "dt": "t", "q": text},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    # [[["translated part", "original part", ...], ...], ...]
    return "".join(part[0] for part in r.json()[0] if part and part[0])


def _google_web(text: str, src: str, tgt: str) -> str:
    return GoogleTranslator(source=src, target=tgt).translate(text) or ""


def _mymemory(text: str, src: str, tgt: str) -> str:
    r = _session.get(
        "https://api.mymemory.translated.net/get",
        params={"q": text, "langpair": f"{src}|{tgt}"},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    data = r.json()
    # Quota and input errors come back as HTTP 200 with the message in translatedText
    if str(data.get("responseStatus")) != "200":
        raise RuntimeError(f"MyMemory {data.get('responseStatus')}: {data.get('responseDetails')}")
    return data["responseData"]["translatedText"] or ""


PROVIDERS: List[Tuple[str, Callable[[str, str, str], str]]] = [
    ("google-gtx", _google_gtx),
    ("google-web", _google_web),
    ("mymemory", _mymemory),
]
_skip_until: Dict[str, float] = {}
_last_used = 0.0
WARM_FOR = 4          # Google drops idle connections within ~10 s: re-open unless just used


def warm_up() -> None:
    """Open the connection to the first provider ahead of time. Called when someone starts
    speaking, so the TLS handshake (~1 s) is done before their sentence needs translating."""
    global _last_used
    if time.monotonic() - _last_used < WARM_FOR or _skip_until.get(PROVIDERS[0][0], 0) > time.monotonic():
        return
    try:
        _session.head("https://translate.googleapis.com/", timeout=TIMEOUT)
        _last_used = time.monotonic()
    except Exception:
        pass


def translate_text(text: str, source_language: str, target_language: str) -> Optional[str]:
    """Translate text. Returns None when every provider fails, so callers never pass the
    untranslated sentence off as a translation."""
    if not text.strip():
        return ""

    src = get_tr_code(source_language)
    tgt = get_tr_code(target_language)
    if src == tgt:
        return text

    global _last_used
    now = _last_used = time.monotonic()
    # Providers in their cool-down go last instead of being dropped: if all are cooling, still try
    ordered = sorted(PROVIDERS, key=lambda p: _skip_until.get(p[0], 0) > now)
    for name, provider in ordered:
        try:
            result = provider(text, src, tgt).strip()
        except Exception as e:
            _skip_until[name] = time.monotonic() + COOLDOWN
            logger.warning(f"[TRANSLATE] {name} failed ({type(e).__name__}: {e}); trying next")
            continue
        if result:
            _skip_until.pop(name, None)
            logger.info(f"[TRANSLATE] {source_language}→{target_language} via {name}: {result}")
            return result

    logger.error(f"[TRANSLATE] {source_language}→{target_language}: every provider failed")
    return None
